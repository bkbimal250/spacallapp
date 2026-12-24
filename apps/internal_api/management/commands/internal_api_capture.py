from django.core.management.base import BaseCommand, CommandError

from apps.internal_api.services.worker_control import SyncControlError, change_control


class Command(BaseCommand):
    help = "Explicitly enable or disable PostgreSQL change capture; enable starts with worker paused."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--enable", action="store_true")
        group.add_argument("--disable", action="store_true")

    def handle(self, *args, **options):
        try:
            control = change_control("enable_capture" if options["enable"] else "disable_capture")
        except SyncControlError as exc:
            raise CommandError(str(exc)) from exc
        capture = "enabled" if control.enabled else "disabled"
        replay = "paused" if control.paused else "resumed"
        self.stdout.write(f"Journal capture {capture}. Replay control {replay}.")
