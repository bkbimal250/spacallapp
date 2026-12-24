from django.core.management.base import BaseCommand

from apps.internal_api.models import ChangeEvent, SyncControl, SyncHeartbeat


class Command(BaseCommand):
    help = "Show capture/worker state and PostgreSQL journal backlog."

    def handle(self, *args, **options):
        control = SyncControl.objects.filter(pk=1).first()
        self.stdout.write(f"Capture enabled: {bool(control and control.enabled)}")
        self.stdout.write(f"Replay control: {'not initialized' if control is None else 'paused' if control.paused else 'resumed'}")
        self.stdout.write(f"Pending events: {ChangeEvent.objects.filter(processed_at__isnull=True).count()}")
        heartbeat = SyncHeartbeat.objects.filter(pk=1).values("last_seen_at", "last_success_at", "last_error_code").first()
        self.stdout.write(f"Worker heartbeat: {heartbeat}")
        try:
            from apps.internal_api.mongodb import database
            db = database()
            db.command("ping")
            self.stdout.write("MongoDB: up")
            self.stdout.write(f"Journal state: {db.sync_state.find_one({'_id': 'journal'})}")
            self.stdout.write(f"Snapshot state: {db.sync_state.find_one({'_id': 'call_logs'}, {'lease_owner': 0})}")
            self.stdout.write(f"Reconciliation state: {db.sync_state.find_one({'_id': 'reconcile'})}")
        except Exception as exc:
            self.stdout.write(f"MongoDB: unavailable ({type(exc).__name__})")
