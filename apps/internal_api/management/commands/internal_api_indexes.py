from django.core.management.base import BaseCommand

from apps.internal_api.mongodb import database


class Command(BaseCommand):
    help = "Explicitly create Internal API MongoDB indexes (never runs during deployment)."

    def handle(self, *args, **options):
        db = database()
        from pymongo import ASCENDING, DESCENDING
        for name in ("countries", "states", "cities", "areas", "branches", "call_logs"):
            db[name].create_index([("source_id", ASCENDING)], unique=True)
        db.call_logs.create_index([("call_time", DESCENDING), ("source_id", DESCENDING)])
        db.call_logs.create_index([("branch_id", ASCENDING), ("call_time", DESCENDING), ("source_id", DESCENDING)])
        db.call_logs.create_index([("branch_id", ASCENDING), ("call_time", ASCENDING)])
        db.call_logs.create_index([("normalized_phone_number", ASCENDING), ("call_time", DESCENDING), ("source_id", DESCENDING)])
        db.call_logs.create_index([("call_type", ASCENDING), ("call_time", DESCENDING)])
        db.call_logs.create_index([("contact_name_key", ASCENDING), ("call_time", DESCENDING)])
        db.branches.create_index([("country_id", ASCENDING), ("state_id", ASCENDING), ("city_id", ASCENDING), ("area_id", ASCENDING)])
        db.branches.create_index([("spa_name_key", ASCENDING), ("source_id", ASCENDING)])
        for name in ("countries", "states", "cities", "areas"):
            db[name].create_index([("name_key", ASCENDING), ("source_id", ASCENDING)])
        db.unique_numbers.create_index([("branch_id", ASCENDING), ("last_call_time", DESCENDING), ("source_id", DESCENDING)])
        db.daily_call_stats.create_index([("branch_id", ASCENDING), ("date", DESCENDING)], unique=True)
        db.daily_call_stats.create_index([("date", DESCENDING), ("branch_id", ASCENDING)])
        db.daily_number_stats.create_index([("branch_id", ASCENDING), ("date", DESCENDING), ("normalized_phone_number", ASCENDING)], unique=True)
        db.daily_number_stats.create_index([("branch_id", ASCENDING), ("normalized_phone_number", ASCENDING), ("date", ASCENDING)])
        db.daily_number_stats.create_index([("date", DESCENDING), ("branch_id", ASCENDING), ("normalized_phone_number", ASCENDING)])
        db.unique_numbers.create_index([("normalized_phone_number", ASCENDING), ("last_call_time", DESCENDING), ("source_id", DESCENDING)])
        self.stdout.write(self.style.SUCCESS("Internal API indexes created"))
