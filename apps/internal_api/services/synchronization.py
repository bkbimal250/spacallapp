from datetime import datetime, timezone
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone as django_timezone

from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.contacts.models import Contact
from apps.locations.models import Area, City, State
from apps.internal_api.models import ChangeEvent, SyncControl
from apps.internal_api.mongodb import database
from apps.internal_api.management.commands.internal_api_backfill import _branch_doc, _call_doc, _country_id, _normalize
from .aggregation import rebuild_day, rebuild_unique_number


def _refresh_branch(db, branch_id):
    branch = Branch.all_objects.select_related("location_state", "location_city", "location_area").filter(pk=branch_id).first()
    if branch is None:
        db.branches.delete_one({"source_id": str(branch_id)})
        return
    doc = _branch_doc(branch)
    db.branches.update_one({"source_id": doc["source_id"]}, {"$set": doc}, upsert=True)
    fields = {key: value for key, value in doc.items() if key in (
        "country_id", "country_name", "state_id", "state_name", "city_id", "city_name", "area_id", "area_name")}
    fields["branch_name"] = doc["spa_name"]
    db.call_logs.update_many({"branch_id": str(branch_id)}, {"$set": fields})


def _refresh_dimension(db, event):
    pk = UUID(event.source_id)
    if event.entity == "state":
        row = State.all_objects.filter(pk=pk).first()
        collection = db.states
        doc = {"source_id": str(pk), "name": row.name, "name_key": row.name.casefold(), "country_id": _country_id(row.country), "country_name": row.country} if row and not row.is_deleted else None
        branches = Branch.all_objects.filter(location_state_id=pk)
    elif event.entity == "city":
        row = City.all_objects.filter(pk=pk).first()
        collection = db.cities
        doc = {"source_id": str(pk), "name": row.name, "name_key": row.name.casefold(), "state_id": str(row.state_id)} if row and not row.is_deleted else None
        branches = Branch.all_objects.filter(location_city_id=pk)
    else:
        row = Area.all_objects.filter(pk=pk).first()
        collection = db.areas
        doc = {"source_id": str(pk), "name": row.name, "name_key": row.name.casefold(), "city_id": str(row.city_id)} if row and not row.is_deleted else None
        branches = Branch.all_objects.filter(location_area_id=pk)
    if doc:
        collection.update_one({"source_id": str(pk)}, {"$set": doc}, upsert=True)
        if event.entity == "state":
            db.countries.update_one({"source_id": doc["country_id"]}, {"$set": {"source_id": doc["country_id"], "name": doc["country_name"], "name_key": doc["country_name"].casefold()}}, upsert=True)
    else:
        collection.delete_one({"source_id": str(pk)})
    for branch_id in branches.values_list("id", flat=True).iterator(chunk_size=200):
        _refresh_branch(db, branch_id)


def _process_event(db, event):
    if event.entity == "call":
        old_doc = db.call_logs.find_one({"source_id": event.source_id}, {"_id": 0, "branch_id": 1, "call_time": 1, "normalized_phone_number": 1})
        call = CallLog.objects.select_related("contact").filter(pk=UUID(event.source_id)).first()
        if call is None:
            db.call_logs.delete_one({"source_id": event.source_id})
            new_doc = None
        else:
            branch = Branch.all_objects.select_related("location_state", "location_city", "location_area").filter(pk=call.branch_id).first() if call.branch_id else None
            doc = _call_doc(call, {branch.pk: _branch_doc(branch)} if branch else {})
            db.call_logs.update_one({"source_id": event.source_id}, {"$set": doc}, upsert=True)
            new_doc = doc
        return [item for item in (old_doc, new_doc) if item]
    elif event.entity == "branch":
        _refresh_branch(db, UUID(event.source_id))
    elif event.entity == "contact":
        contact = Contact.objects.filter(pk=UUID(event.source_id)).first()
        db.call_logs.update_many({"contact_id": event.source_id}, {"$set": {"contact_name": contact.name if contact else None, "contact_name_key": contact.name.casefold() if contact else None}})
    else:
        _refresh_dimension(db, event)
    return []


def process_events():
    if not settings.INTERNAL_SYNC_ENABLED or not SyncControl.objects.filter(pk=1, enabled=True, paused=False).exists():
        return 0
    db = database()
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_xact_lock(1543472909)")
                if not cursor.fetchone()[0]:
                    return 0
        events = list(ChangeEvent.objects.filter(processed_at__isnull=True).order_by("id").select_for_update(skip_locked=True)[:settings.INTERNAL_SYNC_BATCH_SIZE])
        for event in events:
            try:
                affected_days = set()
                affected_numbers = set()
                # Journal metadata survives a Mongo write followed by a PostgreSQL
                # rollback. Include both original locations on each replay.
                if event.entity == "call":
                    for meta in (event.old_data, event.new_data):
                        if not meta or not meta.get("branch_id") or not meta.get("call_time"):
                            continue
                        timestamp = meta["call_time"]
                        if isinstance(timestamp, str):
                            timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                        branch_id = str(meta["branch_id"])
                        affected_days.add((branch_id, timestamp.astimezone(timezone.utc).date().isoformat()))
                        branch = db.branches.find_one({"source_id": branch_id}, {"country_name": 1}) or {}
                        number = _normalize(meta.get("phone_number"), branch.get("country_name"))
                        if number:
                            affected_numbers.add((branch_id, number))
                for item in _process_event(db, event):
                    if item.get("branch_id") and item.get("call_time"):
                        day = item["call_time"].astimezone(timezone.utc).date().isoformat()
                        affected_days.add((item["branch_id"], day))
                        if item.get("normalized_phone_number"):
                            affected_numbers.add((item["branch_id"], item["normalized_phone_number"]))
                for branch_id, day in sorted(affected_days):
                    rebuild_day(db, branch_id, day)
                for branch_id, number in sorted(affected_numbers):
                    rebuild_unique_number(db, branch_id, number)
                event.processed_at = django_timezone.now()
                event.last_attempt_at = event.processed_at
                event.last_error_code = ""
                event.attempt_count += 1
                event.save(update_fields=["processed_at", "last_attempt_at", "last_error_code", "attempt_count"])
            except Exception as exc:
                event.processed_at = None
                event.attempt_count += 1
                event.last_attempt_at = django_timezone.now()
                event.last_error_code = type(exc).__name__[:80]
                event.save(update_fields=["attempt_count", "last_attempt_at", "last_error_code"])
        if events:
            completed = [event for event in events if event.processed_at]
            if completed:
                db.sync_state.update_one({"_id": "journal"}, {"$set": {"last_event_id": completed[-1].pk, "last_synced_at": datetime.now(timezone.utc)}, "$inc": {"processed": len(completed)}}, upsert=True)
        return sum(1 for event in events if event.processed_at)


def reconcile_batch(limit=1000):
    """Compare one range without publishing a clean result before a full sweep."""
    if not settings.INTERNAL_SYNC_ENABLED or not SyncControl.objects.filter(pk=1, enabled=True, paused=False).exists():
        return None
    db = database()
    if not db.sync_state.find_one({"_id": "call_logs", "phase": "complete", "snapshot_complete_at": {"$type": "date"}}):
        return None
    zero = "00000000-0000-0000-0000-000000000000"
    state = db.sync_state.find_one({"_id": "reconcile"}) or {}
    # Legacy checkpoints only measured the most recent range, so restart once.
    after = state.get("after_id", zero) if state.get("sweep_version") == 1 else zero
    fields = ("branch_id", "phone_number", "call_type", "call_time", "duration_seconds")
    source_rows = list(CallLog.objects.filter(pk__gt=UUID(after)).order_by("pk").values_list(
        "pk", "branch_id", "phone_number", "call_type", "call_time", "duration"
    )[:limit + 1])
    mongo_rows = list(db.call_logs.find(
        {"source_id": {"$gt": after}}, {"source_id": 1, "_id": 0, **dict.fromkeys(fields, 1)}, max_time_ms=10000
    ).sort("source_id", 1).limit(limit + 1))
    bounds = []
    if len(source_rows) > limit:
        bounds.append(str(source_rows[limit - 1][0]))
    if len(mongo_rows) > limit:
        bounds.append(mongo_rows[limit - 1]["source_id"])
    upper = min(bounds) if bounds else None

    def bson_time(value):
        return value.replace(microsecond=value.microsecond // 1000 * 1000)

    source = {
        str(pk): (str(branch) if branch else None, phone, kind, bson_time(stamp), duration)
        for pk, branch, phone, kind, stamp, duration in source_rows if upper is None or str(pk) <= upper
    }
    destination = {
        row["source_id"]: tuple(row.get(field) for field in fields)
        for row in mongo_rows if upper is None or row["source_id"] <= upper
    }
    missing = len(source.keys() - destination.keys())
    stale = len(destination.keys() - source.keys()) + sum(
        source[pk] != destination[pk] for pk in source.keys() & destination.keys()
    )
    missing += int(state.get("sweep_missing", 0)) if after != zero else 0
    stale += int(state.get("sweep_stale", 0)) if after != zero else 0
    now = datetime.now(timezone.utc)
    result = {"checked_at": now, "after_id": upper or zero, "sweep_version": 1}
    if upper:
        result.update(sweep_missing=missing, sweep_stale=stale)
    else:
        result.update(missing=missing, stale=stale, sweep_completed_at=now, sweep_missing=0, sweep_stale=0)
    db.sync_state.update_one({"_id": "reconcile"}, {"$set": result}, upsert=True)
    return result
