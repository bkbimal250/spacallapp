from django.core.management.base import BaseCommand

from apps.internal_api.models import SyncControl


class Command(BaseCommand):
    help = "Explicitly enable or disable PostgreSQL change capture; enable starts with worker paused."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--enable", action="store_true")
        group.add_argument("--disable", action="store_true")

    def handle(self, *args, **options):
        control, _ = SyncControl.objects.get_or_create(pk=1, defaults={"enabled": False, "paused": True})
        control.enabled = bool(options["enable"])
        control.paused = True
        control.save(update_fields=["enabled", "paused", "updated_at"])
        self.stdout.write("Capture enabled; worker paused" if control.enabled else "Capture disabled; worker paused")
