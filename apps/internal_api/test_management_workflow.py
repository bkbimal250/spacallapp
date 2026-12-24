import base64
import os
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import resolve
from django.urls.exceptions import Resolver404
from rest_framework.test import APIClient

from django.utils import timezone

from .models import APIClient as CompanyClient, APISecurityAudit, ChangeEvent, SyncControl, SyncHeartbeat
from .security import authenticate


MASTER_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
CURSOR_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
MANAGEMENT = "/api/admin/internal-api/"


@override_settings(
    INTERNAL_API_ENABLED=False,
    INTERNAL_SYNC_ENABLED=False,
    INTERNAL_API_MASTER_KEY=MASTER_KEY,
    INTERNAL_API_CURSOR_SIGNING_KEY=CURSOR_KEY,
    INTERNAL_MONGODB_URI="mongodb://127.0.0.1:27028",
    INTERNAL_MONGODB_DATABASE="internal_api_management_test",
    INTERNAL_API_ENCRYPTION_ENABLED=True,
)
class ManagementWorkflowTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.super_admin = User.objects.create(email="internal-api-admin@example.test", full_name="API Admin", role="super_admin", is_active=True)
        self.admin = User.objects.create(email="internal-api-regular@example.test", full_name="Regular Admin", role="admin", is_active=True)
        self.http = APIClient()
        self.http.force_authenticate(self.super_admin)

    def test_root_management_routes_do_not_inherit_api_v1_prefix(self):
        paths = {
            "overview/": "OverviewView",
            "clients/": "ClientsView",
            "audit/": "AuditView",
            "branch-choices/": "BranchChoicesView",
            "synchronization/": "SyncView",
        }
        for suffix, view_name in paths.items():
            resolved = resolve(f"{MANAGEMENT}{suffix}")
            self.assertEqual(resolved.func.view_class.__name__, view_name)
        with self.assertRaises(Resolver404):
            resolve(f"/api/v1{MANAGEMENT}clients/")

    @patch("apps.internal_api.mongodb.database")
    def test_super_admin_can_inspect_all_status_routes_when_company_api_flag_is_off(self, get_database):
        db = MagicMock()
        db.sync_state.find_one.return_value = None
        get_database.return_value = db
        db.command.return_value = {"ok": 1}
        for suffix in ("overview/", "clients/", "audit/", "branch-choices/", "synchronization/"):
            with self.subTest(endpoint=suffix):
                response = self.http.get(f"{MANAGEMENT}{suffix}")
                self.assertEqual(response.status_code, 200)
        sync = self.http.get(f"{MANAGEMENT}synchronization/")
        self.assertEqual(sync.status_code, 200)
        self.assertFalse(sync.data["api_enabled"])
        self.assertFalse(sync.data["configured"])
        self.assertEqual(sync.data["mongodb"], "up")
        self.assertEqual(APIClient().get("/api/internal/v1/health/").status_code, 404)

    def test_non_super_admin_and_anonymous_management_access_are_rejected(self):
        self.http.force_authenticate(self.admin)
        self.assertEqual(self.http.get(f"{MANAGEMENT}clients/").status_code, 403)
        self.http.force_authenticate(user=None)
        self.assertEqual(self.http.get(f"{MANAGEMENT}clients/").status_code, 401)

    @override_settings(INTERNAL_SYNC_ENABLED=True, INTERNAL_API_ENABLED=False)
    @patch("apps.internal_api.tasks._heartbeat")
    @patch("apps.internal_api.services.synchronization.process_events", return_value=0)
    @patch("apps.internal_api.mongodb.database")
    def test_sync_task_flag_is_independent_from_company_api_flag(self, database, process, heartbeat):
        SyncControl.objects.create(pk=1, enabled=True, paused=False)
        from .tasks import incremental_sync
        self.assertEqual(incremental_sync.run(), 0)
        process.assert_called_once_with()
        heartbeat.assert_called_once()

    @override_settings(INTERNAL_SYNC_ENABLED=True, INTERNAL_API_ENABLED=False)
    @patch("apps.internal_api.mongodb.database")
    def test_sync_health_reports_progress_heartbeat_lag_and_sanitized_failure_rows(self, get_database):
        SyncControl.objects.create(pk=1, enabled=True, paused=False)
        SyncHeartbeat.objects.create(pk=1, task_name="incremental_sync", last_seen_at=timezone.now(), last_success_at=timezone.now(), last_error_code="", last_processed_count=4, last_lag_seconds=0)
        db = MagicMock()
        checked_at = timezone.now()
        state = {
            "journal": {"last_synced_at": checked_at},
            "call_logs": {"phase": "complete", "snapshot_complete_at": checked_at, "source_total": 0, "processed": 0, "daily_complete_at": checked_at, "aggregated_days": 2, "aggregated_numbers": 3},
            "reconcile": {"checked_at": checked_at, "sweep_completed_at": checked_at, "missing": 0, "stale": 0},
        }
        db.sync_state.find_one.side_effect = lambda query, *_args, **_kwargs: state[query["_id"]]
        db.command.return_value = {"ok": 1}
        get_database.return_value = db
        status = self.http.get(f"{MANAGEMENT}synchronization/")
        self.assertEqual(status.status_code, 200)
        self.assertFalse(status.data["api_enabled"])
        self.assertTrue(status.data["worker_heartbeat"]["fresh"])
        self.assertEqual(status.data["snapshot_state"]["calls_percent"], 100)
        self.assertEqual(status.data["aggregate_readiness"]["state"], "ready")

        ChangeEvent.objects.create(entity="call", source_id="00000000-0000-0000-0000-000000000011", action="upsert", old_data={"phone_number": "+919876543210"}, attempt_count=2, last_error_code="TimeoutError")
        status = self.http.get(f"{MANAGEMENT}synchronization/")
        self.assertEqual(status.data["failed_event_count"], 1)
        self.assertEqual(status.data["failed_events"][0]["last_error_code"], "TimeoutError")
        self.assertNotIn("old_data", status.data["failed_events"][0])
        self.assertEqual(status.data["aggregate_readiness"]["reason"], "journal_backlog")

    @override_settings(INTERNAL_SYNC_ENABLED=True)
    def test_capture_and_worker_controls_share_persisted_state(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        path = f"{MANAGEMENT}synchronization/"
        with self.assertRaisesMessage(CommandError, "Enable journal capture"):
            call_command("internal_api_worker", "resume")
        self.assertFalse(SyncControl.objects.exists())
        self.assertTrue(self.http.post(path, {"action": "enable_capture"}).data["paused"])
        call_command("internal_api_worker", "resume")
        before = SyncControl.objects.get(pk=1).updated_at
        self.assertFalse(self.http.post(path, {"action": "enable_capture"}).data["paused"])
        self.assertEqual(SyncControl.objects.get(pk=1).updated_at, before)
        with override_settings(INTERNAL_SYNC_ENABLED=False):
            call_command("internal_api_worker", "pause")
            self.assertEqual(self.http.post(path, {"action": "disable_capture"}).status_code, 200)
        control = SyncControl.objects.get(pk=1)
        self.assertFalse(control.enabled)
        self.assertTrue(control.paused)

    @override_settings(INTERNAL_SYNC_ENABLED=True)
    def test_sync_tasks_skip_when_another_postgresql_session_has_lock(self):
        from django.db import connection
        from .services.worker_control import SYNC_LOCK_ID
        from .tasks import incremental_sync, reconcile

        separate = connection.copy()
        try:
            with separate.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(%s)", [SYNC_LOCK_ID])
            with patch("apps.internal_api.mongodb.database") as get_database:
                self.assertIsNone(incremental_sync.run())
                self.assertIsNone(reconcile.run())
                get_database.assert_not_called()
            self.assertFalse(SyncHeartbeat.objects.exists())
        finally:
            separate.close()

    def test_create_policy_rotation_disable_and_permanent_revocation(self):
        branch_id = "00000000-0000-0000-0000-000000000011"
        response = self.http.post(f"{MANAGEMENT}clients/", {
            "name": "Test reporting client", "permissions": ["call-logs"],
            "branch_ids": [branch_id], "all_branches": False,
        }, format="json")
        self.assertEqual(response.status_code, 201)
        public = response.data["client"]
        old_secret = response.data["api_secret"]
        self.assertEqual(public["branch_ids"], [branch_id])
        self.assertIn("call-logs", public["permissions"])
        self.assertTrue(authenticate(self._external_request(public["client_id"], old_secret)))

        rotated = self.http.post(f"{MANAGEMENT}clients/{public['client_id']}/rotate/secret/", {}, format="json")
        self.assertEqual(rotated.status_code, 200)
        self.assertIsNone(authenticate(self._external_request(public["client_id"], old_secret)))
        new_secret = rotated.data["api_secret"]
        self.assertTrue(authenticate(self._external_request(public["client_id"], new_secret)))

        disabled = self.http.patch(f"{MANAGEMENT}clients/{public['client_id']}/", {"active": False}, format="json")
        self.assertEqual(disabled.status_code, 200)
        self.assertIsNone(authenticate(self._external_request(public["client_id"], new_secret)))
        self.http.patch(f"{MANAGEMENT}clients/{public['client_id']}/", {"active": True}, format="json")
        self.assertTrue(authenticate(self._external_request(public["client_id"], new_secret)))

        revoked = self.http.post(f"{MANAGEMENT}clients/{public['client_id']}/revoke/", {"reason": "Integration test"}, format="json")
        self.assertEqual(revoked.status_code, 200)
        self.assertIsNotNone(revoked.data["revoked_at"])
        self.assertFalse(revoked.data["active"])
        self.assertIsNone(authenticate(self._external_request(public["client_id"], new_secret)))
        self.assertEqual(self.http.patch(f"{MANAGEMENT}clients/{public['client_id']}/", {"active": True}, format="json").status_code, 409)
        self.assertEqual(self.http.post(f"{MANAGEMENT}clients/{public['client_id']}/rotate/secret/", {}, format="json").status_code, 409)
        self.assertEqual(APISecurityAudit.objects.filter(client__client_id=public["client_id"], action="revoke", metadata__reason="Integration test").count(), 1)

    def _external_request(self, client_id, secret):
        from django.test import RequestFactory
        return RequestFactory().get("/api/internal/v1/health/", HTTP_X_CLIENT_ID=client_id, HTTP_X_API_SECRET=secret)

