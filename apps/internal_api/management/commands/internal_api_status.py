from django.core.management.base import BaseCommand

from apps.internal_api.models import ChangeEvent, SyncControl


class Command(BaseCommand):
    help = "Show capture/worker state and PostgreSQL journal backlog."

    def handle(self, *args, **options):
        control = SyncControl.objects.filter(pk=1).first()
        self.stdout.write(f"Capture enabled: {bool(control and control.enabled)}")
        self.stdout.write(f"Worker paused: {bool(control and control.paused)}")
        self.stdout.write(f"Pending events: {ChangeEvent.objects.filter(processed_at__isnull=True).count()}")
        try:
            from apps.internal_api.mongodb import database
            db = database()
            db.command("ping")
            self.stdout.write("MongoDB: up")
            self.stdout.write(f"Journal state: {db.sync_state.find_one({'_id': 'journal'})}")
            self.stdout.write(f"Snapshot state: {db.sync_state.find_one({'_id': 'call_logs'})}")
        except Exception as exc:
            self.stdout.write(f"MongoDB: unavailable ({type(exc).__name__})")
