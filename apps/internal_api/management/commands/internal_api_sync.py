from django.core.management.base import BaseCommand

from apps.internal_api.services.synchronization import process_events


class Command(BaseCommand):
    help = "Run one bounded Internal API journal replay batch in the foreground."

    def handle(self, *args, **options):
        self.stdout.write(f"Processed {process_events()} events")
