"""Idempotent, bounded MongoDB rollups. All dates are UTC reporting days."""

from datetime import date, datetime, time, timedelta, timezone

from pymongo import ASCENDING, ReplaceOne

KINDS = ("incoming", "outgoing", "missed", "rejected")


def day_bounds(day):
    start = datetime.combine(date.fromisoformat(day), time.min, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


def _group_fields():
    fields = {
        "_id": "$normalized_phone_number",
        "total_calls": {"$sum": 1},
        "total_duration_seconds": {"$sum": "$duration_seconds"},
        "first_call_time": {"$min": "$call_time"},
        "last_call_time": {"$max": "$call_time"},
        "contact_name": {"$max": "$contact_name"},
    }
    for kind in KINDS:
        fields[f"{kind}_calls"] = {"$sum": {"$cond": [{"$eq": ["$call_type", kind]}, 1, 0]}}
        fields[f"{kind}_duration_seconds"] = {"$sum": {"$cond": [{"$eq": ["$call_type", kind]}, "$duration_seconds", 0]}}
        fields[f"{kind}_first_call_time"] = {"$min": {"$cond": [{"$eq": ["$call_type", kind]}, "$call_time", None]}}
        fields[f"{kind}_last_call_time"] = {"$max": {"$cond": [{"$eq": ["$call_type", kind]}, "$call_time", None]}}
    return fields


def rebuild_day(db, branch_id, day, *, max_time_ms=30000):
    """Replace one branch/day from call documents, then remove stale rollups."""
    start, end = day_bounds(day)
    match = {"branch_id": branch_id, "call_time": {"$gte": start, "$lt": end}}
    generation = datetime.now(timezone.utc).isoformat()
    number_match = {**match, "normalized_phone_number": {"$type": "string"}}
    cursor = db.call_logs.aggregate(
        [{"$match": number_match}, {"$group": _group_fields()}],
        allowDiskUse=True, maxTimeMS=max_time_ms, batchSize=500,
    )
    pending = []
    count = 0
    for row in cursor:
        number = row.pop("_id")
        key = {"branch_id": branch_id, "date": day, "normalized_phone_number": number}
        pending.append(ReplaceOne(key, {**key, **row, "generation": generation}, upsert=True))
        count += 1
        if len(pending) >= 500:
            db.daily_number_stats.bulk_write(pending, ordered=False)
            pending.clear()
    if pending:
        db.daily_number_stats.bulk_write(pending, ordered=False)
    # A failed run leaves its checkpoint unchanged. Replaying this slice is safe.
    db.daily_number_stats.delete_many({"branch_id": branch_id, "date": day, "generation": {"$ne": generation}})
    types = list(db.call_logs.aggregate(
        [{"$match": match}, {"$group": {"_id": "$call_type", "calls": {"$sum": 1}, "duration_seconds": {"$sum": "$duration_seconds"}}}],
        maxTimeMS=max_time_ms,
    ))
    if not types:
        db.daily_call_stats.delete_one({"branch_id": branch_id, "date": day})
        return count
    by_type = {row["_id"]: {"calls": row["calls"], "duration_seconds": row["duration_seconds"]} for row in types}
    db.daily_call_stats.replace_one(
        {"branch_id": branch_id, "date": day},
        {"branch_id": branch_id, "date": day, "by_type": by_type, "total_calls": sum(row["calls"] for row in types), "total_duration_seconds": sum(row["duration_seconds"] for row in types)},
        upsert=True,
    )
    return count


def first_day(db):
    row = db.call_logs.find_one(
        {"branch_id": {"$type": "string"}},
        {"branch_id": 1, "call_time": 1},
        sort=[("branch_id", ASCENDING), ("call_time", ASCENDING)],
    )
    return (row["branch_id"], row["call_time"].date().isoformat()) if row else None


def next_day(db, branch_id, day):
    _, end = day_bounds(day)
    row = db.call_logs.find_one(
        {"branch_id": branch_id, "call_time": {"$gte": end}},
        {"call_time": 1}, sort=[("call_time", ASCENDING)],
    )
    if row:
        return branch_id, row["call_time"].date().isoformat()
    row = db.call_logs.find_one(
        {"branch_id": {"$gt": branch_id}},
        {"branch_id": 1, "call_time": 1},
        sort=[("branch_id", ASCENDING), ("call_time", ASCENDING)],
    )
    return (row["branch_id"], row["call_time"].date().isoformat()) if row else None


def _rollup_number(db, branch_id, number, daily_rows):
    total = {"total_calls": 0, "total_duration_seconds": 0, **{f"{kind}_calls": 0 for kind in KINDS}}
    first = last = None
    contact = None
    for row in daily_rows:
        for field in total:
            total[field] += row.get(field, 0)
        if first is None or row["first_call_time"] < first:
            first = row["first_call_time"]
        if last is None or row["last_call_time"] > last:
            last = row["last_call_time"]
            contact = row.get("contact_name")
        for kind in KINDS:
            total[f"{kind}_duration_seconds"] = total.get(f"{kind}_duration_seconds", 0) + row.get(f"{kind}_duration_seconds", 0)
            previous = total.get(f"{kind}_first_call_time")
            if row.get(f"{kind}_first_call_time") and (previous is None or row[f"{kind}_first_call_time"] < previous):
                total[f"{kind}_first_call_time"] = row[f"{kind}_first_call_time"]
            previous = total.get(f"{kind}_last_call_time")
            if row.get(f"{kind}_last_call_time") and (previous is None or row[f"{kind}_last_call_time"] > previous):
                total[f"{kind}_last_call_time"] = row[f"{kind}_last_call_time"]
            total[f"{kind}_calls"] = total.get(f"{kind}_calls", 0) + row.get(f"{kind}_calls", 0)
    key = {"source_id": f"{branch_id}:{number}"}
    db.unique_numbers.replace_one(key, {
        **key, "branch_id": branch_id, "normalized_phone_number": number,
        **total, "first_call_time": first, "last_call_time": last, "contact_name": contact,
        "types": {kind: {key: total.get(f"{kind}_{key}") for key in ("calls", "duration_seconds", "first_call_time", "last_call_time")} for kind in KINDS},
    }, upsert=True)


def rebuild_unique_number(db, branch_id, number):
    rows = db.daily_number_stats.find(
        {"branch_id": branch_id, "normalized_phone_number": number}, {"_id": 0},
    ).sort("date", ASCENDING).batch_size(500)
    # A number normally has at most one row per reporting day. Keep the
    # operation resumable and bounded by time, not by all call documents.
    daily = list(rows)
    if daily:
        _rollup_number(db, branch_id, number, daily)
    else:
        db.unique_numbers.delete_one({"source_id": f"{branch_id}:{number}"})


def rebuild_unique_batch(db, after=None, *, limit=1000):
    """Roll up at most `limit` numbers, with a resumable (branch, number) cursor."""
    query = {}
    if after:
        branch_id, number = after
        query = {"$or": [
            {"branch_id": branch_id, "normalized_phone_number": {"$gt": number}},
            {"branch_id": {"$gt": branch_id}},
        ]}
    cursor = db.daily_number_stats.find(query, {"_id": 0}).sort([
        ("branch_id", ASCENDING), ("normalized_phone_number", ASCENDING), ("date", ASCENDING),
    ]).batch_size(500)
    current = None
    rows = []
    completed = 0
    last = after
    more = False
    for row in cursor:
        key = (row["branch_id"], row["normalized_phone_number"])
        if current is not None and key != current:
            _rollup_number(db, current[0], current[1], rows)
            completed += 1
            last = current
            if completed >= limit:
                more = True
                break
            rows = []
        current = key
        rows.append(row)
    else:
        if current is not None:
            _rollup_number(db, current[0], current[1], rows)
            completed += 1
            last = current
    cursor.close()
    return last, completed, more
