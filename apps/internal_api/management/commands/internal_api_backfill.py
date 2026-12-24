import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument, UpdateOne

from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.locations.models import Area, City, State
from apps.internal_api.mongodb import database
from apps.internal_api.models import SyncControl
from apps.internal_api.services.aggregation import first_day, next_day, rebuild_day, rebuild_unique_batch
from apps.internal_api.services.worker_control import sync_lock


def _country_id(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _normalize(number, country):
    if not number or not re.fullmatch(r"\+?[0-9 ()-]+", number):
        return None
    digits = re.sub(r"\D", "", number or "")
    if number and number.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if country == "India" and len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    return None


def _branch_doc(branch):
    state = branch.location_state
    city = branch.location_city
    area = branch.location_area
    country = state.country if state else None
    return {
        "source_id": str(branch.pk), "spa_name": branch.spa_name, "spa_name_key": branch.spa_name.casefold(), "code": branch.code,
        "branch_id": str(branch.pk), "country_id": _country_id(country) if country else None,
        "country_name": country, "state_id": str(state.pk) if state else None,
        "state_name": state.name if state else branch.state,
        "city_id": str(city.pk) if city else None,
        "city_name": city.name if city else branch.city,
        "area_id": str(area.pk) if area else None,
        "area_name": area.name if area else branch.area,
        "is_active": branch.is_active, "is_deleted": branch.is_deleted,
    }


def _call_doc(call, branches):
    branch = branches.get(call.branch_id)
    geo = {key: branch.get(key) for key in (
        "branch_id", "country_id", "country_name", "state_id", "state_name",
        "city_id", "city_name", "area_id", "area_name",
    )} if branch else {"branch_id": str(call.branch_id) if call.branch_id else None}
    country = geo.get("country_name")
    return {
        "source_id": str(call.pk), **geo, "branch_name": branch["spa_name"] if branch else None,
        "phone_number": call.phone_number,
        "contact_id": str(call.contact_id) if call.contact_id else None,
        "normalized_phone_number": _normalize(call.phone_number, country),
        "contact_name": call.contact.name if call.contact_id else None,
        "contact_name_key": call.contact.name.casefold() if call.contact_id else None,
        "call_type": call.call_type, "duration_seconds": call.duration,
        "call_time": call.call_time, "source_updated_at": call.updated_at,
        "synced_at": datetime.now(timezone.utc),
    }


class Command(BaseCommand):
    help = "Explicit, resumable call snapshot and historical daily/number aggregation."

    def add_arguments(self, parser):
        parser.add_argument("--max-batches", type=int, default=1)
        parser.add_argument("--sleep-ms", type=int, default=250)

    def handle(self, *args, **options):
        if not settings.INTERNAL_SYNC_ENABLED:
            raise CommandError("Enable INTERNAL_SYNC_ENABLED for explicit backfill")
        with sync_lock() as acquired:
            if not acquired:
                raise CommandError("Another synchronization operation is running. Retry this batch later.")
            self._backfill(**options)

    def _backfill(self, **options):
        if not SyncControl.objects.filter(pk=1, enabled=True, paused=False).exists():
            raise CommandError("Enable journal capture and resume replay before starting backfill")
        if options["max_batches"] < 1 or not 0 <= options["sleep_ms"] <= 60000:
            raise CommandError("Invalid backfill bounds")
        db = database()
        if not any(index.get("unique") and index.get("key") == [("source_id", 1)] for index in db.call_logs.index_information().values()):
            raise CommandError("Run internal_api_indexes before backfill")
        now = datetime.now(timezone.utc)
        token = str(uuid.uuid4())
        try:
            lease = db.sync_state.find_one_and_update(
                {"_id": "call_logs", "$or": [{"lease_until": {"$lt": now}}, {"lease_until": {"$exists": False}}]},
                {"$set": {"lease_owner": token, "lease_until": now + timedelta(minutes=5)}},
                upsert=True, return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError as exc:
            raise CommandError("Another backfill owns the lease") from exc
        if lease is None or lease.get("lease_owner") != token:
            raise CommandError("Another backfill owns the lease")
        progress_fields = {}
        if not lease.get("backfill_started_at"):
            progress_fields["backfill_started_at"] = now
        if "source_total" not in lease:
            progress_fields["source_total"] = CallLog.objects.count()
        if progress_fields:
            db.sync_state.update_one(
                {"_id": "call_logs", "lease_owner": token},
                {"$set": progress_fields},
            )
        stop = threading.Event()
        lost = threading.Event()

        def heartbeat():
            while not stop.wait(30):
                try:
                    result = db.sync_state.update_one(
                        {"_id": "call_logs", "lease_owner": token},
                        {"$set": {"lease_until": datetime.now(timezone.utc) + timedelta(minutes=5)}},
                    )
                    if not result.matched_count:
                        lost.set()
                        return
                except Exception:
                    lost.set()
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        try:
            phase = lease.get("phase", "init")
            if phase == "init":
                self._dimensions(db)
                result = db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$set": {"phase": "calls"}})
                if not result.matched_count:
                    raise CommandError("Backfill lease lost")
                phase = "calls"
            for _ in range(options["max_batches"]):
                if lost.is_set():
                    raise CommandError("Backfill lease lost")
                if not SyncControl.objects.filter(pk=1, enabled=True, paused=False).exists():
                    raise CommandError("Replay was paused or capture disabled. Snapshot checkpoint retained.")
                if phase == "calls":
                    phase = self._calls(db, token)
                elif phase == "days":
                    phase = self._days(db, token)
                elif phase == "unique":
                    phase = self._unique(db, token)
                else:
                    break
                time.sleep(options["sleep_ms"] / 1000)
            self.stdout.write(f"Backfill phase: {phase}")
        finally:
            stop.set()
            thread.join(timeout=2)
            db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$unset": {"lease_owner": "", "lease_until": ""}})

    def _dimensions(self, db):
        for model, collection, convert in (
            (State, "states", lambda x: {"source_id": str(x.pk), "name": x.name, "name_key": x.name.casefold(), "country_id": _country_id(x.country), "country_name": x.country}),
            (City, "cities", lambda x: {"source_id": str(x.pk), "name": x.name, "name_key": x.name.casefold(), "state_id": str(x.state_id)}),
            (Area, "areas", lambda x: {"source_id": str(x.pk), "name": x.name, "name_key": x.name.casefold(), "city_id": str(x.city_id)}),
        ):
            pending = []
            for row in model.objects.filter(is_deleted=False).iterator(chunk_size=500):
                pending.append(UpdateOne({"source_id": str(row.pk)}, {"$set": convert(row)}, upsert=True))
                if len(pending) >= 500:
                    db[collection].bulk_write(pending, ordered=False)
                    pending.clear()
            if pending:
                db[collection].bulk_write(pending, ordered=False)
        countries = State.objects.filter(is_deleted=False).values_list("country", flat=True).distinct()
        for name in countries:
            db.countries.update_one({"source_id": _country_id(name)}, {"$set": {"source_id": _country_id(name), "name": name, "name_key": name.casefold()}}, upsert=True)
        pending = []
        for row in Branch.all_objects.select_related("location_state", "location_city", "location_area").iterator(chunk_size=500):
            doc = _branch_doc(row)
            pending.append(UpdateOne({"source_id": doc["source_id"]}, {"$set": doc}, upsert=True))
            if len(pending) >= 500:
                db.branches.bulk_write(pending, ordered=False)
                pending.clear()
        if pending:
            db.branches.bulk_write(pending, ordered=False)

    def _calls(self, db, token):
        state = db.sync_state.find_one({"_id": "call_logs"}, {"last_source_id": 1}) or {}
        query = CallLog.objects.select_related("contact").order_by("id")
        if state.get("last_source_id"):
            query = query.filter(id__gt=uuid.UUID(state["last_source_id"]))
        rows = list(query[:settings.INTERNAL_SYNC_BATCH_SIZE])
        if not rows:
            db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$set": {"phase": "days", "call_snapshot_complete_at": datetime.now(timezone.utc)}})
            return "days"
        branch_ids = {row.branch_id for row in rows if row.branch_id}
        branches = {row.pk: _branch_doc(row) for row in Branch.all_objects.filter(pk__in=branch_ids).select_related("location_state", "location_city", "location_area")}
        db.call_logs.bulk_write([UpdateOne({"source_id": str(row.pk)}, {"$set": _call_doc(row, branches)}, upsert=True) for row in rows], ordered=False)
        result = db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$set": {"last_source_id": str(rows[-1].pk), "last_synced_at": datetime.now(timezone.utc)}, "$inc": {"processed": len(rows)}})
        if not result.matched_count:
            raise CommandError("Backfill lease lost")
        return "calls"

    def _days(self, db, token):
        state = db.sync_state.find_one({"_id": "call_logs"}) or {}
        current = next_day(db, state["aggregate_branch"], state["aggregate_day"]) if state.get("aggregate_branch") else first_day(db)
        if current is None:
            db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$set": {"phase": "unique", "daily_complete_at": datetime.now(timezone.utc)}})
            return "unique"
        branch_id, day = current
        rebuild_day(db, branch_id, day)
        result = db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, {"$set": {"aggregate_branch": branch_id, "aggregate_day": day}, "$inc": {"aggregated_days": 1}})
        if not result.matched_count:
            raise CommandError("Backfill lease lost")
        return "days"

    def _unique(self, db, token):
        state = db.sync_state.find_one({"_id": "call_logs"}) or {}
        after = (state["unique_branch"], state["unique_number"]) if state.get("unique_branch") else None
        last, count, more = rebuild_unique_batch(db, after, limit=settings.INTERNAL_SYNC_BATCH_SIZE)
        update = {"$inc": {"aggregated_numbers": count}}
        if last:
            update["$set"] = {"unique_branch": last[0], "unique_number": last[1]}
        if not more:
            update.setdefault("$set", {}).update({"phase": "complete", "snapshot_complete_at": datetime.now(timezone.utc)})
        result = db.sync_state.update_one({"_id": "call_logs", "lease_owner": token}, update)
        if not result.matched_count:
            raise CommandError("Backfill lease lost")
        return "unique" if more else "complete"
