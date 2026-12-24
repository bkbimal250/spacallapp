"""End-to-end company API tests against the isolated Django PostgreSQL test database."""
import base64
import json
import os
import uuid
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from unittest.mock import patch

from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.devices.models import Device
from apps.locations.models import Area, City, State
from rest_framework.test import APIClient

from .encryption import unwrap_key
from .models import APIAudit, APISecurityAudit, APIClient as CompanyClient


MASTER_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
CURSOR_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()


@override_settings(DEBUG=True, INTERNAL_API_ENABLED=True, INTERNAL_API_MASTER_KEY=MASTER_KEY, INTERNAL_API_CURSOR_SIGNING_KEY=CURSOR_KEY)
class CompanyAPIWorkflowIntegrationTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        state = State.objects.create(name="Maharashtra", country="India")
        city = City.objects.create(name="Pune", state=state)
        area = Area.objects.create(name="Central", city=city)
        self.branch_a = Branch.objects.create(spa_name="Alpha", code="SQL-A", postal_code=411001,
            location_state=state, location_city=city, location_area=area)
        self.branch_b = Branch.objects.create(spa_name="Beta", code="SQL-B", postal_code=411002)
        self.device = Device.objects.create(branch=self.branch_a, device_id="api-sql-device", is_registered=True)
        User = get_user_model()
        self.admin = User.objects.create(email=f"api-flow-{uuid.uuid4().hex[:8]}@example.test", full_name="Integration Admin", role="super_admin", is_active=True)
        self.management = APIClient()
        self.management.force_authenticate(self.admin)

    def make_call(self, branch, phone, stamp, *, kind="incoming", duration=0, contact=None):
        call = CallLog(branch=branch, device=self.device, phone_number=phone, call_time=stamp, call_type=kind,
                       duration=duration, sim_slot=1, contact=contact, call_hash=uuid.uuid4().hex)
        CallLog.objects.bulk_create([call])
        return call

    def read(self, issued, endpoint, **params):
        client = CompanyClient.objects.get(client_id=issued["client"]["client_id"])
        response = self._call_endpoint(client.client_id, issued["api_secret"], endpoint, params)
        return response.status_code, self._decrypt(response, client, unwrap_key(client.encrypted_key))

    def _create_client(self, name, branches, permissions=None, phone_access="masked"):
        response = self.management.post("/api/admin/internal-api/clients/", {
            "name": name,
            "permissions": permissions or ["call-logs"],
            "branch_ids": branches,
            "all_branches": False,
            "phone_access": phone_access,
            "max_page_size": 50,
            "max_date_range_days": 31,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    @staticmethod
    def _decrypt(response, client, key):
        envelope = response.json()
        aad = f"1:{client.client_id}:{envelope['key_id']}:{envelope['request_id']}:{response.status_code}".encode()
        raw = AESGCM(key).decrypt(
            base64.b64decode(envelope["nonce"]),
            base64.b64decode(envelope["ciphertext"]) + base64.b64decode(envelope["tag"]),
            aad,
        )
        return json.loads(raw)

    def _call(self, client_id, secret):
        http = APIClient()
        http.credentials(HTTP_X_CLIENT_ID=client_id, HTTP_X_API_SECRET=secret)
        return http.get("/api/internal/v1/call-logs/")

    def _call_endpoint(self, client_id, secret, endpoint, params=None):
        http = APIClient()
        http.credentials(HTTP_X_CLIENT_ID=client_id, HTTP_X_API_SECRET=secret)
        return http.get(f"/api/internal/v1/{endpoint}/", params or {})

    def test_filters_summaries_and_history_use_postgresql(self):
        from django.db.models import Sum

        stamp = datetime(2026, 5, 13, 23, 59, tzinfo=timezone.utc)
        first = self.make_call(self.branch_a, "9876543210", stamp, duration=17)
        self.make_call(self.branch_a, "+91 98765 43210", stamp, kind="outgoing", duration=8)
        self.make_call(self.branch_b, "+919876543210", stamp, duration=200)
        self.make_call(self.branch_a, "+12025550124", datetime(2026, 5, 14, tzinfo=timezone.utc), kind="missed")
        issued = self._create_client("Direct reads", [str(self.branch_a.pk)],
            ["call-logs", "call-logs-summary", "unique-numbers", "unique-numbers-history", "analytics-daily",
             "countries", "states", "cities", "areas", "branches", "search", "health"], "full")
        params = {"date_from": "2026-05-13", "date_to": "2026-05-13", "country_id": "india"}
        status, numbers = self.read(issued, "unique-numbers", **params)
        self.assertEqual(status, 200, numbers)
        self.assertEqual(len(numbers["data"]), 1)
        expected = CallLog.objects.filter(
            branch=self.branch_a, call_time__gte=datetime(2026, 5, 13, tzinfo=timezone.utc),
            call_time__lt=datetime(2026, 5, 14, tzinfo=timezone.utc),
        ).aggregate(total=Sum("duration"))["total"]
        self.assertEqual(numbers["data"][0]["total_duration_seconds"], expected)
        self.assertEqual(numbers["data"][0]["branches"], [str(self.branch_a.pk)])
        self.assertEqual(numbers["data"][0]["total_calls"], 2)
        status, summary = self.read(issued, "call-logs/summary", phone_number="+919876543210", **params)
        self.assertEqual(status, 200, summary)
        self.assertEqual(summary["data"]["by_type"]["incoming"], {"calls": 1, "duration_seconds": 17})
        self.assertEqual(self.read(issued, "analytics/daily", **params)[1]["data"], [{"date": "2026-05-13", "calls": 2}])
        status, history = self.read(issued, "unique-numbers/history", phone_number="+919876543210", **params)
        self.assertEqual(status, 200, history)
        self.assertEqual(len(history["data"]), 2)
        for endpoint, key in (("countries", "name"), ("states", "country_id"), ("cities", "state_id"),
                              ("areas", "city_id"), ("branches", "branch_id")):
            status, result = self.read(issued, endpoint)
            self.assertEqual(status, 200, result)
            self.assertEqual(len(result["data"]), 1)
            self.assertIn(key, result["data"][0])
        self.assertEqual(self.read(issued, "search", search="Al", category="branches")[1]["data"][0]["spa_name"], "Alpha")
        self.assertEqual(self.read(issued, "search", search="In", category="countries")[1]["data"], [{"name": "India", "source_id": "india"}])
        self.assertEqual(len(self.read(issued, "search", search="+91987", category="call_logs", **params)[1]["data"]), 2)
        self.assertEqual(self.read(issued, "call-logs", branch_id=str(self.branch_b.pk))[1]["data"], [])
        self.assertEqual(self.read(issued, f"call-logs/{first.pk}")[0], 200)
        self.assertEqual(self.read(issued, "health")[1]["data"]["postgresql"], "up")
        self.assertEqual(self.read(issued, "call-logs", branch_id="bad-uuid")[0], 400)

    def test_tied_keyset_pages_and_signed_cursors(self):
        stamp = datetime.now(timezone.utc)
        for i in range(3):
            self.make_call(self.branch_a, f"+1202555010{i}", stamp, duration=1)
        issued = self._create_client("Paging", [str(self.branch_a.pk)], ["call-logs", "unique-numbers"], "full")
        for endpoint, key in (("call-logs", "source_id"), ("unique-numbers", "phone_number")):
            cursor = None
            found = []
            for _ in range(3):
                params = {"page_size": 1, "date_filter": "today"}
                if cursor:
                    params["cursor"] = cursor
                status, payload = self.read(issued, endpoint, **params)
                self.assertEqual(status, 200, payload)
                found.append(payload["data"][0][key])
                cursor = payload["pagination"]["next_cursor"]
                if cursor:
                    self.assertEqual(self.read(issued, endpoint, cursor=cursor + "bad", date_filter="today")[0], 400)
            self.assertEqual(len(set(found)), 3)
            self.assertIsNone(cursor)

    def test_company_cannot_write_and_query_timeout_is_encrypted(self):
        issued = self._create_client("Read only", [str(self.branch_a.pk)])
        client = CompanyClient.objects.get(client_id=issued["client"]["client_id"])
        request = APIClient()
        request.credentials(HTTP_X_CLIENT_ID=client.client_id, HTTP_X_API_SECRET=issued["api_secret"])
        for verb in (request.post, request.patch, request.put, request.delete):
            response = verb("/api/internal/v1/call-logs/")
            self.assertEqual(response.status_code, 405)
        self.assertFalse(CallLog.objects.exists())

        def check_sql_guard(*args):
            with connection.cursor() as cursor:
                cursor.execute("SHOW transaction_read_only")
                self.assertEqual(cursor.fetchone()[0], "on")
                cursor.execute("SELECT pg_sleep(1)")

        with override_settings(INTERNAL_API_STATEMENT_TIMEOUT_MS=100), patch("apps.internal_api.views.execute", side_effect=check_sql_guard):
            status, payload = self.read(issued, "call-logs")
        self.assertEqual(status, 503)
        self.assertEqual(payload["reason"], "postgresql_query_timeout")
        self.assertEqual(APIAudit.objects.filter(client=client, status=503).count(), 1)

    def test_company_request_permissions_rotation_disable_expiry_revoke_and_audit(self):
        branch_a, branch_b = str(self.branch_a.pk), str(self.branch_b.pk)
        stamp = datetime.now(timezone.utc)
        call_a = self.make_call(self.branch_a, "+919876543210", stamp)
        call_b = self.make_call(self.branch_b, "+919876543211", stamp)
        created = self._create_client("Branch A integration", [branch_a])
        client = CompanyClient.objects.get(client_id=created["client"]["client_id"])
        key = unwrap_key(client.encrypted_key)
        secret = created["api_secret"]

        response = self._call(client.client_id, secret)
        self.assertEqual(response.status_code, 200)
        data = self._decrypt(response, client, key)
        self.assertEqual([row["source_id"] for row in data["data"]], [str(call_a.pk)])
        self.assertEqual(data["data"][0]["phone_number"], "*********3210")
        other = self._create_client("Branch B integration", [branch_b])
        other_client = CompanyClient.objects.get(client_id=other["client"]["client_id"])
        other_response = self._call(other_client.client_id, other["api_secret"])
        self.assertEqual([row["source_id"] for row in self._decrypt(other_response, other_client, unwrap_key(other_client.encrypted_key))["data"]], [str(call_b.pk)])

        rotated_secret = self.management.post(f"/api/admin/internal-api/clients/{client.client_id}/rotate/secret/", {}, format="json").data["api_secret"]
        self.assertEqual(self._call(client.client_id, secret).status_code, 401)
        self.assertEqual(self._call(client.client_id, rotated_secret).status_code, 200)
        rotated_key = self.management.post(f"/api/admin/internal-api/clients/{client.client_id}/rotate/key/", {}, format="json").data["encryption_key_base64"]
        client.refresh_from_db()
        new_key = base64.b64decode(rotated_key)
        key_response = self._call(client.client_id, rotated_secret)
        self.assertEqual(key_response.status_code, 200)
        self.assertEqual(self._decrypt(key_response, client, new_key)["success"], True)
        with self.assertRaises(Exception):
            self._decrypt(key_response, client, key)

        expired = self.management.patch(f"/api/admin/internal-api/clients/{client.client_id}/", {"expires_at": "2020-01-01T00:00:00Z"}, format="json")
        self.assertEqual(expired.status_code, 200)
        self.assertEqual(self._call(client.client_id, rotated_secret).status_code, 401)
        self.management.patch(f"/api/admin/internal-api/clients/{client.client_id}/", {"expires_at": None}, format="json")
        self.management.patch(f"/api/admin/internal-api/clients/{client.client_id}/", {"active": False}, format="json")
        self.assertEqual(self._call(client.client_id, rotated_secret).status_code, 401)
        self.management.patch(f"/api/admin/internal-api/clients/{client.client_id}/", {"active": True}, format="json")
        self.assertEqual(self._call(client.client_id, rotated_secret).status_code, 200)
        self.management.post(f"/api/admin/internal-api/clients/{client.client_id}/revoke/", {"reason": "integration-test"}, format="json")
        self.assertEqual(self._call(client.client_id, rotated_secret).status_code, 401)
        self.assertEqual(APIAudit.objects.filter(client=client, status=200).count(), 4)
        self.assertTrue(APISecurityAudit.objects.filter(client=client, action="revoke", metadata__reason="integration-test").exists())
