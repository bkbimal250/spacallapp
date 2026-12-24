from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from apps.calllogs.models import CallLog
from apps.internal_api.mongodb import database
from apps.internal_api.services.synchronization import reconcile_batch
from apps.internal_api.services.worker_control import sync_lock


class Command(BaseCommand):
    help = "Compare a bounded range, or advance the application's reconciliation checkpoint."

    def add_arguments(self, parser):
        parser.add_argument("--after-id", default="00000000-0000-0000-0000-000000000000")
        parser.add_argument("--limit", type=int, default=1000)
        parser.add_argument("--advance", action="store_true", help="Record one bounded comparison in the persisted sweep")

    def handle(self, *args, **options):
        try:
            after = UUID(options["after_id"])
        except ValueError as exc:
            raise CommandError("Invalid UUID") from exc
        limit = options["limit"]
        if not 1 <= limit <= 10000:
            raise CommandError("limit must be between 1 and 10000")
        if options["advance"]:
            if after.int:
                raise CommandError("--advance resumes the persisted cursor. Omit --after-id.")
            with sync_lock() as acquired:
                if not acquired:
                    raise CommandError("Another synchronization operation is running. Retry later.")
                result = reconcile_batch(limit)
            if result is None:
                raise CommandError("Configure sync, enable capture, resume replay and complete the snapshot first")
            if "sweep_completed_at" in result:
                self.stdout.write(f"Sweep completed. Missing: {result['missing']}; stale: {result['stale']}")
            else:
                self.stdout.write(f"Sweep checkpoint advanced. Missing so far: {result['sweep_missing']}; stale: {result['sweep_stale']}")
            return
        db = database()
        source = [str(pk) for pk in CallLog.objects.filter(pk__gt=after).order_by("pk").values_list("pk", flat=True)[:limit]]
        destination = [row["source_id"] for row in db.call_logs.find({"source_id": {"$gt": str(after)}}, {"source_id": 1, "_id": 0}, max_time_ms=10000).sort("source_id", 1).limit(limit)]
        upper = min(source[-1], destination[-1]) if source and destination else (source[-1] if source else (destination[-1] if destination else None))
        source_set = {pk for pk in source if upper and pk <= upper}
        destination_set = {pk for pk in destination if upper and pk <= upper}
        self.stdout.write(f"Compared through: {upper or 'end'}")
        self.stdout.write(f"PostgreSQL: {len(source_set)}; MongoDB: {len(destination_set)}")
        self.stdout.write(f"Missing in MongoDB: {len(source_set - destination_set)}; stale in MongoDB: {len(destination_set - source_set)}")
        self.stdout.write(f"Next --after-id: {upper or 'end'}")
