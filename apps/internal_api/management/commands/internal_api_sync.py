from django.core.management.base import BaseCommand

from apps.internal_api.tasks import _replay_batch
from apps.internal_api.services.worker_control import sync_lock
from django.conf import settings
from django.core.management.base import CommandError


class Command(BaseCommand):
    help = "Run one bounded Internal API journal replay batch in the foreground."

    def handle(self, *args, **options):
        if not settings.INTERNAL_SYNC_ENABLED:
            raise CommandError("INTERNAL_SYNC_ENABLED is false")
        with sync_lock() as acquired:
            if not acquired:
                raise CommandError("Another synchronization operation is running")
            processed = _replay_batch()
        if processed is None:
            raise CommandError("Enable capture, resume replay and complete the historical snapshot first")
        self.stdout.write(f"Processed {processed} events")
