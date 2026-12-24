"""End-to-end company API tests. MongoDB is restricted to a random local test database."""
import base64
import json
import os
import uuid
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from . import mongodb
from .encryption import unwrap_key
from .models import APIAudit, APISecurityAudit, APIClient as CompanyClient


TEST_MONGO_URI = os.environ.get("INTERNAL_TEST_MONGO_URI", "")
MASTER_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
CURSOR_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()


@override_settings(DEBUG=True, INTERNAL_API_ENABLED=True, INTERNAL_SYNC_ENABLED=False, INTERNAL_API_MASTER_KEY=MASTER_KEY, INTERNAL_API_CURSOR_SIGNING_KEY=CURSOR_KEY)
class CompanyAPIWorkflowIntegrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if not TEST_MONGO_URI.startswith(("mongodb://127.0.0.1:", "mongodb://localhost:")):
            raise RuntimeError("These integration tests require an isolated localhost MongoDB URI")
        super().setUpClass()

    def setUp(self):
        from pymongo import MongoClient
        self.db_name = "internal_api_flow_test_" + uuid.uuid4().hex
        self.settings_override = override_settings(INTERNAL_MONGODB_URI=TEST_MONGO_URI, INTERNAL_MONGODB_DATABASE=self.db_name)
        self.settings_override.enable()
        self.mongo = MongoClient(TEST_MONGO_URI, tz_aware=True, serverSelectionTimeoutMS=3000)
        self.db = self.mongo[self.db_name]
        self._reset_shared_pool()
        User = get_user_model()
        self.admin = User.objects.create(email=f"api-flow-{uuid.uuid4().hex[:8]}@example.test", full_name="Integration Admin", role="super_admin", is_active=True)
        self.management = APIClient()
        self.management.force_authenticate(self.admin)

    def tearDown(self):
        self.db.drop_collection("call_logs")
        self.mongo.drop_database(self.db_name)
        self.mongo.close()
        self._reset_shared_pool()
        self.settings_override.disable()

    @staticmethod
    def _reset_shared_pool():
        if mongodb._client is not None:
            mongodb._client.close()
        mongodb._client = None
        mongodb._pid = None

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

    @override_settings(INTERNAL_SYNC_ENABLED=True, INTERNAL_SYNC_INTERVAL_SECONDS=30)
    def test_aggregate_reads_require_readiness_and_filter_phone_in_e164_format(self):
        from django.utils import timezone

        branch_id = str(uuid.uuid4())
        now = timezone.now()
        today = now.astimezone(timezone.utc).date().isoformat()
        self.db.branches.insert_one({"source_id": branch_id, "branch_id": branch_id, "is_deleted": False})
        self.db.call_logs.insert_one({"source_id": "call-ready", "branch_id": branch_id, "call_time": now, "normalized_phone_number": "+919876543210", "call_type": "incoming", "duration_seconds": 23})
        self.db.daily_call_stats.insert_one({"branch_id": branch_id, "date": today, "by_type": {"incoming": {"calls": 1, "duration_seconds": 23}}})
        self.db.unique_numbers.insert_one({"source_id": f"{branch_id}:+919876543210", "branch_id": branch_id, "normalized_phone_number": "+919876543210", "total_calls": 1, "total_duration_seconds": 23, "first_call_time": now, "last_call_time": now, "contact_name": "Test", "types": {"incoming": {"calls": 1, "duration_seconds": 23}, "outgoing": {"calls": 0, "duration_seconds": 0}, "missed": {"calls": 0, "duration_seconds": 0}, "rejected": {"calls": 0, "duration_seconds": 0}}})
        self.db.daily_number_stats.insert_one({"branch_id": branch_id, "date": today, "normalized_phone_number": "+919876543210", "total_calls": 1, "total_duration_seconds": 23, "first_call_time": now, "last_call_time": now, "contact_name": "Test", "incoming_calls": 1, "outgoing_calls": 0, "missed_calls": 0, "rejected_calls": 0, "types": {"incoming": {"calls": 1, "duration_seconds": 23}}})
        self.db.sync_state.insert_many([
            {"_id": "call_logs", "phase": "complete", "snapshot_complete_at": now},
            {"_id": "journal", "worker_last_seen_at": now, "worker_last_success_at": now, "worker_last_error_code": ""},
            {"_id": "reconcile", "checked_at": now, "sweep_completed_at": now, "missing": 0, "stale": 0},
        ])
        created = self._create_client("Ready aggregate client", [branch_id], ["call-logs-summary", "unique-numbers"], "full")
        client = CompanyClient.objects.get(client_id=created["client"]["client_id"])

        summary_response = self._call_endpoint(client.client_id, created["api_secret"], "call-logs/summary", {"date_filter": "today"})
        self.assertEqual(summary_response.status_code, 200)
        self.assertEqual(self._decrypt(summary_response, client, unwrap_key(client.encrypted_key))["data"]["by_type"]["incoming"]["calls"], 1)

        invalid_phone = self._call_endpoint(client.client_id, created["api_secret"], "unique-numbers", {"date_filter": "today", "phone_number": "9876543210"})
        self.assertEqual(invalid_phone.status_code, 400)
        self.assertIn("international format", self._decrypt(invalid_phone, client, unwrap_key(client.encrypted_key))["error"])

        valid_phone = self._call_endpoint(client.client_id, created["api_secret"], "unique-numbers", {"date_filter": "today", "phone_number": "+919876543210", "call_type": "incoming", "page_size": "50"})
        self.assertEqual(valid_phone.status_code, 200)
        data = self._decrypt(valid_phone, client, unwrap_key(client.encrypted_key))
        self.assertEqual(data["data"][0]["phone_number"], "+919876543210")

        masked = self._create_client("Masked phone client", [branch_id], ["unique-numbers"])
        masked_client = CompanyClient.objects.get(client_id=masked["client"]["client_id"])
        masked_lookup = self._call_endpoint(masked_client.client_id, masked["api_secret"], "unique-numbers", {"phone_number": "+919876543210"})
        self.assertEqual(masked_lookup.status_code, 403)
        self.assertIn("full phone access", self._decrypt(masked_lookup, masked_client, unwrap_key(masked_client.encrypted_key))["error"])

        unsupported = self._call_endpoint(client.client_id, created["api_secret"], "unique-numbers", {"unsupported_filter": "x"})
        self.assertEqual(unsupported.status_code, 400)

        self.db.sync_state.delete_one({"_id": "reconcile"})
        not_ready = self._call_endpoint(client.client_id, created["api_secret"], "call-logs/summary", {"date_filter": "today"})
        self.assertEqual(not_ready.status_code, 503)
        self.assertEqual(self._decrypt(not_ready, client, unwrap_key(client.encrypted_key))["reason"], "reconciliation_missing_or_stale")

    @override_settings(INTERNAL_SYNC_ENABLED=True)
    def test_initialize_replay_and_read(self):
        from django.core.management import call_command
        from apps.branches.models import Branch
        from apps.devices.models import Device
        from apps.calllogs.models import CallLog
        from .tasks import incremental_sync, reconcile
        from .models import ChangeEvent, SyncHeartbeat

        branch = Branch.objects.create(spa_name="Fixture", code="FIX", city="Pune", state="Maharashtra", postal_code=411001)
        device = Device.objects.create(branch=branch, device_id="fixture-device", is_registered=True)
        call = CallLog(branch=branch, device=device, call_time=datetime.now(timezone.utc),
                       duration=10, call_type="incoming", sim_slot=1, phone_number="+12025550123")
        CallLog.objects.bulk_create([call])
        path = "/api/admin/internal-api/synchronization/"
        call_command("internal_api_indexes")
        self.assertEqual(self.management.post(path, {"action": "enable_capture"}).status_code, 200)
        incremental_sync.run()
        self.assertFalse(SyncHeartbeat.objects.exists())
        self.assertEqual(self.management.post(path, {"action": "resume"}).status_code, 200)
        call_command("internal_api_backfill", max_batches=1, sleep_ms=0)
        self.assertEqual(self.db.sync_state.find_one({"_id": "call_logs"})["processed"], 1)
        self.assertIsNone(incremental_sync.run())
        call_command("internal_api_backfill", max_batches=20, sleep_ms=0)

        other = Branch.objects.create(spa_name="Second fixture", code="FIX2", city="Pune", state="Maharashtra", postal_code=411001)
        inserted = CallLog(branch=other, device=device, call_time=call.call_time,
                           duration=5, call_type="incoming", sim_slot=1, phone_number="+12025550124",
                           call_hash="internal-api-fixture-insert")
        CallLog.objects.bulk_create([inserted])
        self.assertGreater(incremental_sync.run(), 0)
        self.assertEqual(self.db.call_logs.count_documents({}), 2)
        from .services.synchronization import reconcile_batch
        first_range = reconcile_batch(limit=1)
        self.assertNotIn("sweep_completed_at", first_range)
        self.assertNotIn("sweep_completed_at", self.db.sync_state.find_one({"_id": "reconcile"}))
        self.assertIn("sweep_completed_at", reconcile_batch(limit=1))
        CallLog.objects.filter(pk=inserted.pk).delete()
        CallLog.objects.filter(pk=call.pk).update(branch=other, duration=42)
        from unittest.mock import patch
        from .services.synchronization import rebuild_unique_number

        def interrupt_move(db, branch_id, number):
            if branch_id == str(branch.pk):
                raise RuntimeError("synthetic interruption after the call document moved")
            return rebuild_unique_number(db, branch_id, number)

        with patch("apps.internal_api.services.synchronization.rebuild_unique_number", side_effect=interrupt_move):
            incremental_sync.run()
        self.assertTrue(ChangeEvent.objects.filter(source_id=str(call.pk), processed_at__isnull=True).exists())
        self.assertGreater(incremental_sync.run(), 0)
        self.assertEqual(self.db.call_logs.count_documents({}), 1)
        self.assertEqual(self.db.daily_call_stats.count_documents({"branch_id": str(branch.pk)}), 0)
        self.assertEqual(self.db.unique_numbers.count_documents({"branch_id": str(branch.pk)}), 0)
        self.assertEqual(incremental_sync.run(), 0)
        reconcile.run()
        denied = self._create_client("Previous branch", [str(branch.pk)], ["call-logs"])
        denied_client = CompanyClient.objects.get(client_id=denied["client"]["client_id"])
        denied_response = self._call(denied_client.client_id, denied["api_secret"])
        self.assertEqual(denied_response.status_code, 200)
        self.assertEqual(self._decrypt(denied_response, denied_client, unwrap_key(denied_client.encrypted_key))["data"], [])

        self.assertEqual(self.management.get(path).data["aggregate_readiness"]["state"], "ready")
        expected_duration = CallLog.objects.get(pk=call.pk, branch=other).duration
        created = self._create_client("Fixture client", [str(other.pk)], ["call-logs", "call-logs-summary", "unique-numbers"])
        client = CompanyClient.objects.get(client_id=created["client"]["client_id"])
        for endpoint in ("call-logs", "call-logs/summary", "unique-numbers"):
            response = self._call_endpoint(client.client_id, created["api_secret"], endpoint, {"date_filter": "today"})
            payload = self._decrypt(response, client, unwrap_key(client.encrypted_key))
            self.assertEqual(response.status_code, 200, payload.get("reason"))
            if endpoint == "call-logs/summary":
                self.assertEqual(payload["data"]["by_type"]["incoming"]["duration_seconds"], expected_duration)
            else:
                self.assertEqual(len(payload["data"]), 1)

    @override_settings(INTERNAL_SYNC_ENABLED=True)
    def test_call_logs_does_not_return_empty_success_before_snapshot(self):
        created = self._create_client("Snapshot gated client", [], ["call-logs"])
        client = CompanyClient.objects.get(client_id=created["client"]["client_id"])
        response = self._call(client.client_id, created["api_secret"])
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self._decrypt(response, client, unwrap_key(client.encrypted_key))["reason"], "historical_snapshot_incomplete")

    @override_settings(INTERNAL_SYNC_ENABLED=True)
    def test_company_request_permissions_rotation_disable_expiry_revoke_and_audit(self):
        branch_a, branch_b = str(uuid.uuid4()), str(uuid.uuid4())
        self.db.call_logs.insert_many([
            {"source_id": "call-a", "branch_id": branch_a, "call_time": datetime(2026, 12, 1, tzinfo=timezone.utc), "phone_number": "+919876543210", "normalized_phone_number": "+919876543210", "call_type": "incoming"},
            {"source_id": "call-b", "branch_id": branch_b, "call_time": datetime(2026, 12, 1, tzinfo=timezone.utc), "phone_number": "+919876543211", "normalized_phone_number": "+919876543211", "call_type": "incoming"},
        ])
        now = datetime.now(timezone.utc)
        self.db.sync_state.insert_many([
            {"_id": "call_logs", "phase": "complete", "snapshot_complete_at": now},
            {"_id": "journal", "worker_last_success_at": now, "worker_last_error_code": "", "worker_last_lag_seconds": 0},
            {"_id": "reconcile", "checked_at": now, "sweep_completed_at": now, "missing": 0, "stale": 0},
        ])
        created = self._create_client("Branch A integration", [branch_a])
        client = CompanyClient.objects.get(client_id=created["client"]["client_id"])
        key = unwrap_key(client.encrypted_key)
        secret = created["api_secret"]

        response = self._call(client.client_id, secret)
        self.assertEqual(response.status_code, 200)
        data = self._decrypt(response, client, key)
        self.assertEqual([row["source_id"] for row in data["data"]], ["call-a"])
        self.assertEqual(data["data"][0]["phone_number"], "*********3210")
        other = self._create_client("Branch B integration", [branch_b])
        other_client = CompanyClient.objects.get(client_id=other["client"]["client_id"])
        other_response = self._call(other_client.client_id, other["api_secret"])
        self.assertEqual([row["source_id"] for row in self._decrypt(other_response, other_client, unwrap_key(other_client.encrypted_key))["data"]], ["call-b"])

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

