from django.core.management.base import BaseCommand, CommandError

from apps.internal_api.services.worker_control import SyncControlError, change_control


class Command(BaseCommand):
    help = "Pause or resume Internal API journal replay without changing capture."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("pause", "resume"))

    def handle(self, *args, **options):
        try:
            control = change_control(options["action"])
        except SyncControlError as exc:
            raise CommandError(str(exc)) from exc
        state = "paused" if control.paused else "resumed"
        capture = "enabled" if control.enabled else "disabled"
        self.stdout.write(f"Replay control {state}. Journal capture {capture}.")
