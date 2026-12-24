"""Opt-in real MongoDB tests. URI must point at an isolated local service."""
import os
import unittest
import uuid
from datetime import datetime, timezone

from django.test import SimpleTestCase
from pymongo import MongoClient

from .services.aggregation import rebuild_day, rebuild_unique_batch, rebuild_unique_number


@unittest.skipUnless(os.environ.get("INTERNAL_TEST_MONGO_URI"), "isolated MongoDB URI not provided")
class HistoricalAggregationTests(SimpleTestCase):
    def setUp(self):
        uri = os.environ["INTERNAL_TEST_MONGO_URI"]
        if not uri.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:")):
            raise RuntimeError("Integration tests require a localhost MongoDB service")
        self.mongo = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=3000)
        self.name = "internal_api_test_" + uuid.uuid4().hex
        self.db = self.mongo[self.name]

    def tearDown(self):
        self.mongo.drop_database(self.name)
        self.mongo.close()

    def test_snapshot_retry_update_and_delete(self):
        self.db.call_logs.insert_many([
            {"source_id": str(i), "branch_id": "branch-a", "call_time": datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
             "normalized_phone_number": "+919876543210", "call_type": "incoming", "duration_seconds": 10,
             "contact_name": "Synthetic"} for i in range(10000)
        ])
        for _ in range(2):
            rebuild_day(self.db, "branch-a", "2026-01-01")
            rebuild_unique_batch(self.db, limit=1)
            self.assertEqual(self.db.unique_numbers.find_one({})["total_calls"], 10000)
            self.assertEqual(self.db.daily_call_stats.find_one({})["total_duration_seconds"], 100000)
        self.db.call_logs.update_one({"source_id": "0"}, {"$set": {"duration_seconds": 20}})
        self.db.call_logs.delete_one({"source_id": "1"})
        rebuild_day(self.db, "branch-a", "2026-01-01")
        rebuild_unique_number(self.db, "branch-a", "+919876543210")
        row = self.db.unique_numbers.find_one({})
        self.assertEqual(row["total_calls"], 9999)
        self.assertEqual(row["total_duration_seconds"], 100000)
