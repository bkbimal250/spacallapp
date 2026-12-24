from datetime import datetime, timezone

from django.conf import settings

from .aggregation import KINDS
from ..security import scope_query, decode_cursor, encode_cursor


class AggregateNotReady(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def assert_read_ready(db, now=None):
    """Refuse aggregate reads until the Mongo snapshot and replay signals are current.

    This uses Mongo status documents only; company-facing reads never query
    PostgreSQL for business records or synchronization status.
    """
    if not settings.INTERNAL_SYNC_ENABLED:
        raise AggregateNotReady("synchronization_disabled")
    now = now or datetime.now(timezone.utc)
    snapshot = db.sync_state.find_one({"_id": "call_logs"}, {"_id": 0, "phase": 1, "snapshot_complete_at": 1}, max_time_ms=3000) or {}
    if snapshot.get("phase") != "complete" or not snapshot.get("snapshot_complete_at"):
        raise AggregateNotReady("historical_snapshot_incomplete")
    journal = db.sync_state.find_one({"_id": "journal"}, {"_id": 0}, max_time_ms=3000) or {}
    worker_at = journal.get("worker_last_success_at")
    if not worker_at or (now - worker_at).total_seconds() > max(120, settings.INTERNAL_SYNC_INTERVAL_SECONDS * 5):
        raise AggregateNotReady("worker_heartbeat_missing_or_stale")
    if journal.get("worker_last_error_code"):
        raise AggregateNotReady("synchronization_event_retry_pending")
    if int(journal.get("worker_last_lag_seconds", 0)) > max(120, settings.INTERNAL_SYNC_INTERVAL_SECONDS * 5):
        raise AggregateNotReady("journal_backlog")
    reconcile = db.sync_state.find_one({"_id": "reconcile"}, {
        "_id": 0, "checked_at": 1, "sweep_completed_at": 1, "missing": 1, "stale": 1,
        "sweep_missing": 1, "sweep_stale": 1,
    }, max_time_ms=3000) or {}
    checked_at = reconcile.get("checked_at")
    if not reconcile.get("sweep_completed_at") or not checked_at or (now - checked_at).total_seconds() > 900:
        raise AggregateNotReady("reconciliation_missing_or_stale")
    if any(reconcile.get(field, 0) for field in ("missing", "stale", "sweep_missing", "sweep_stale")):
        raise AggregateNotReady("reconciliation_gaps")


def query_scope(db, client, filters):
    scope = scope_query(client)
    for field in ("country_id", "state_id", "city_id", "area_id", "branch_id"):
        if field in filters:
            values = filters[field]
            if field == "branch_id" and not client.all_branches:
                values = sorted(set(values) & set(client.branch_ids))
            scope[field] = {"$in": values}
    scope.update({"is_deleted": False})
    ids = db.branches.distinct("branch_id", scope, maxTimeMS=3000)
    result = {"branch_id": {"$in": ids}}
    if "date_from" in filters:
        result["date"] = {"$gte": filters["date_from"][:10], "$lt": filters["date_to"][:10]}
    if "phone_number" in filters:
        result["normalized_phone_number"] = filters["phone_number"]
    return result


def unique_page(db, request, client, filters, size):
    query = query_scope(db, client, filters)
    daily = "date_from" in filters
    collection = db.daily_number_stats if daily else db.unique_numbers
    kind = filters.get("call_type")
    prefix = f"{kind}_" if daily and kind else f"types.{kind}." if kind else ""
    if kind:
        query[prefix + "calls"] = {"$gt": 0}
    grouped = {"_id": "$normalized_phone_number", "branches": {"$addToSet": "$branch_id"}, "contact_name": {"$max": "$contact_name"}}
    for field in ("total_calls", "total_duration_seconds"):
        grouped[field] = {"$sum": "$" + (prefix + ("calls" if field == "total_calls" else "duration_seconds") if kind else field)}
    grouped["first_call_time"] = {"$min": "$" + prefix + "first_call_time"}
    grouped["last_call_time"] = {"$max": "$" + prefix + "last_call_time"}
    for call_type in KINDS:
        grouped[call_type + "_calls"] = {"$sum": ("$" + call_type + "_calls") if not kind else ("$" + prefix + "calls" if call_type == kind else 0)}
    pipeline = [{"$match": query}, {"$group": grouped}]
    binding = {**filters, "endpoint": "unique-numbers", "sort": "last_call_time,number:desc"}
    if request.GET.get("cursor"):
        value = decode_cursor(client, binding, request.GET["cursor"])
        stamp = datetime.fromisoformat(value[0])
        pipeline.append({"$match": {"$or": [{"last_call_time": {"$lt": stamp}}, {"last_call_time": stamp, "_id": {"$lt": value[1]}}]}})
    pipeline += [{"$sort": {"last_call_time": -1, "_id": -1}}, {"$limit": size + 1}]
    rows = list(collection.aggregate(pipeline, maxTimeMS=3000))
    more = len(rows) > size
    rows = rows[:size]
    token = encode_cursor(client, binding, [rows[-1]["last_call_time"].isoformat(), rows[-1]["_id"]]) if more else None
    for row in rows:
        number = row.pop("_id")
        row["phone_number"] = number if client.phone_access == "full" else "*" * max(0, len(number)-4) + number[-4:]
        row["unique_branch_count"] = len(row["branches"])
    return {"success": True, "data": rows, "pagination": {"next_cursor": token, "has_more": more, "page_size": size}}


def summary(db, client, filters, daily=False):
    if "date_from" not in filters:
        raise ValueError("A date range is required")
    query = query_scope(db, client, filters)
    collection = db.daily_number_stats if "phone_number" in filters else db.daily_call_stats
    fields = {"_id": "$date" if daily else None}
    for kind in KINDS:
        if filters.get("call_type") and kind != filters["call_type"]:
            continue
        count = f"${kind}_calls" if "phone_number" in filters else f"$by_type.{kind}.calls"
        duration = f"$types.{kind}.total_duration_seconds" if "phone_number" in filters else f"$by_type.{kind}.duration_seconds"
        fields[kind] = {"$sum": count}
        fields[kind + "_duration"] = {"$sum": duration}
    rows = list(collection.aggregate([{"$match": query}, {"$group": fields}, {"$sort": {"_id": 1}}], maxTimeMS=3000))
    if daily:
        return {"success": True, "data": [{"date": r["_id"], "calls": sum(r.get(k, 0) for k in KINDS)} for r in rows]}
    row = rows[0] if rows else {}
    return {"success": True, "data": {"by_type": {k: {"calls": row.get(k, 0), "duration_seconds": row.get(k + "_duration", 0)} for k in KINDS if not filters.get("call_type") or filters["call_type"] == k}}}
