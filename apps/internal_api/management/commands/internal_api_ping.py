from django.core.management.base import BaseCommand

from apps.internal_api.mongodb import ping


class Command(BaseCommand):
    help = "Validate configured MongoDB connectivity without changing data."

    def handle(self, *args, **options):
        ping()
        self.stdout.write(self.style.SUCCESS("MongoDB reachable"))
