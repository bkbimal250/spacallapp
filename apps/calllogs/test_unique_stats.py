from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import User
from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.devices.models import Device


@override_settings(ENABLE_DEVICE_SESSIONS=False)
class UniqueCallStatsTests(APITestCase):
    def setUp(self):
        self.branch = Branch.objects.create(spa_name="Unique test", code="UN-01", city="Pune",
                                            state="Maharashtra", postal_code=411001)
        self.other = Branch.objects.create(spa_name="Other", code="UN-02", city="Pune",
                                           state="Maharashtra", postal_code=411002)
        self.device = Device.objects.create(branch=self.branch, device_id="UN-DEVICE",
                                            secret_key="test-secret", is_registered=True)
        self.other_device = Device.objects.create(branch=self.other, device_id="UN-OTHER",
                                                  secret_key="other-secret", is_registered=True)
        self.user = User.objects.create_user(email="unique@example.com", password="test-password",
                                             full_name="Test Manager", role="spa_manager", branch=self.branch)
        self.headers = {
            "HTTP_AUTHORIZATION": "Bearer " + str(RefreshToken.for_user(self.user).access_token),
            "HTTP_X_DEVICE_ID": self.device.device_id,
            "HTTP_X_DEVICE_SECRET": self.device.secret_key,
        }
        self.url = "/api/v1/calllogs/unique-stats/"
        self.index = 0

    def add(self, number, category, at=None, device=None, sim=1):
        self.index += 1
        device = device or self.device
        return CallLog.objects.create(branch=device.branch, device=device, phone_number=number,
            call_type=category, duration=0, sim_slot=sim, call_time=at or timezone.now(),
            call_hash="unique-test-" + str(self.index))

    def test_distinct_categories_and_postgres_reference(self):
        for number in ("9876543210", "+91 98765 43210", "00919876543210"):
            self.add(number, "incoming")
        self.add("+449876543210", "incoming")
        self.add("+919876543210", "missed")
        self.add("9876543210", "outgoing")
        self.add("8765432109", "rejected")
        for number in ("", "Private", "Unknown", "Unavailable", "0000000000"):
            self.add(number, "incoming")
        self.add("7654321098", "incoming", device=self.other_device)
        today = timezone.localdate().isoformat()
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url, {"start_date": today, "end_date": today}, **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data, {"incoming": 2, "outgoing": 1, "missed": 1, "rejected": 1, "total_unique": 3})
        aggregate_sql = [q["sql"] for q in queries if "COUNT(DISTINCT" in q["sql"]]
        self.assertEqual(len(aggregate_sql), 1)
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN " + aggregate_sql[0])
            plan = "\n".join(row[0] for row in cursor.fetchall())
        print("\nUnique aggregate plan (isolated test data):\n" + plan)
        # Independent SQL reference for the known test numbers, without the ORM expression.
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT call_type, COUNT(DISTINCT CASE
                    WHEN phone_number IN ('9876543210', '+91 98765 43210', '00919876543210', '+919876543210')
                    THEN '+919876543210'
                    WHEN phone_number = '+449876543210' THEN '+449876543210'
                    WHEN phone_number = '8765432109' THEN '+918765432109'
                    END)
                FROM call_logs WHERE device_id = %s AND branch_id = %s GROUP BY call_type
            """, [self.device.pk, self.branch.pk])
            reference = dict(cursor.fetchall())
        self.assertEqual({key: response.data[key] for key in reference}, reference)
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT COUNT(DISTINCT CASE
                    WHEN phone_number IN ('9876543210', '+91 98765 43210', '00919876543210', '+919876543210')
                    THEN '+919876543210'
                    WHEN phone_number = '+449876543210' THEN '+449876543210'
                    WHEN phone_number = '8765432109' THEN '+918765432109'
                    END)
                FROM call_logs WHERE device_id = %s AND branch_id = %s
                  AND call_type IN ('incoming', 'outgoing', 'missed', 'rejected')
            """, [self.device.pk, self.branch.pk])
            self.assertEqual(response.data["total_unique"], cursor.fetchone()[0])

    def test_dates_sim_empty_and_boundaries(self):
        zone = ZoneInfo("Asia/Kolkata")
        start = datetime(2025, 1, 2, tzinfo=zone)
        self.add("9876543210", "incoming", start - timedelta(microseconds=1))
        self.add("8765432109", "incoming", start, sim=2)
        self.add("7654321098", "missed", start + timedelta(days=1))
        self.device.sim_2_number = "2222222222"
        self.device.save(update_fields=["sim_2_number"])
        params = {"start_date": "2025-01-02", "end_date": "2025-01-02"}
        self.assertEqual(self.client.get(self.url, params, **self.headers).data,
                         {"incoming": 1, "outgoing": 0, "missed": 0, "rejected": 0, "total_unique": 1})
        self.assertEqual(self.client.get(self.url, {**params, "sim_number": "2222222222"}, **self.headers).data["incoming"], 1)
        self.assertEqual(self.client.get(self.url, {"start_date": "2020-01-01", "end_date": "2020-01-02"}, **self.headers).data["incoming"], 0)
        self.assertEqual(self.client.get(self.url, {"start_date": "2025-01-03", "end_date": "2025-01-02"}, **self.headers).status_code, 400)
        self.assertEqual(self.client.get(self.url, {"quick_date": "custom"}, **self.headers).status_code, 400)
        for preset in ("today", "yesterday"):
            self.assertEqual(self.client.get(self.url, {"quick_date": preset}, **self.headers).status_code, 200)

    def test_authorization_and_existing_api(self):
        self.add("9876543210", "incoming")
        self.add("8765432109", "incoming", device=self.other_device)
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
        self.assertEqual(self.client.get(self.url, {"device": self.other_device.device_id}, **self.headers).status_code, 403)
        self.assertEqual(self.client.get(self.url, {}, **{**self.headers,
            "HTTP_X_DEVICE_ID": self.other_device.device_id,
            "HTTP_X_DEVICE_SECRET": self.other_device.secret_key}).status_code, 403)
        overview = self.client.get("/api/v1/dashboard/overview/", {"quick_date": "today"}, **self.headers)
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(overview.data["incoming"], 1)
        self.assertIn("total", overview.data)
        self.device.is_blocked = True
        self.device.save(update_fields=["is_blocked"])
        self.assertIn(self.client.get(self.url, {}, **self.headers).status_code, (401, 403))

    def test_presets_use_kolkata_day_at_utc_midnight_boundary(self):
        zone = ZoneInfo("Asia/Kolkata")
        midnight = datetime(2025, 1, 3, tzinfo=zone)
        self.add("9876543210", "incoming", midnight - timedelta(seconds=1))
        self.add("8765432109", "missed", midnight)
        self.add("7654321098", "rejected", midnight + timedelta(days=1))
        with patch("django.utils.timezone.now", return_value=midnight + timedelta(minutes=15)):
            today = self.client.get(self.url, {"quick_date": "today"}, **self.headers)
            yesterday = self.client.get(self.url, {"quick_date": "yesterday"}, **self.headers)
        self.assertEqual(today.status_code, 200)
        self.assertEqual(today.data, {"incoming": 0, "outgoing": 0, "missed": 1, "rejected": 0, "total_unique": 1})
        self.assertEqual(yesterday.data, {"incoming": 1, "outgoing": 0, "missed": 0, "rejected": 0, "total_unique": 1})
