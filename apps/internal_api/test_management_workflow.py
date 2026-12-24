import base64
import os

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import resolve
from django.urls.exceptions import Resolver404
from rest_framework.test import APIClient

from .models import APIClient as CompanyClient, APISecurityAudit
from .security import authenticate


MASTER_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
CURSOR_KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
MANAGEMENT = "/api/admin/internal-api/"


@override_settings(
    INTERNAL_API_ENABLED=False,
    INTERNAL_API_MASTER_KEY=MASTER_KEY,
    INTERNAL_API_CURSOR_SIGNING_KEY=CURSOR_KEY,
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
        }
        for suffix, view_name in paths.items():
            resolved = resolve(f"{MANAGEMENT}{suffix}")
            self.assertEqual(resolved.func.view_class.__name__, view_name)
        with self.assertRaises(Resolver404):
            resolve(f"/api/v1{MANAGEMENT}clients/")

    def test_super_admin_can_inspect_status_when_company_api_flag_is_off(self):
        for suffix in ("overview/", "clients/", "audit/", "branch-choices/"):
            with self.subTest(endpoint=suffix):
                self.assertEqual(self.http.get(f"{MANAGEMENT}{suffix}").status_code, 200)
        overview = self.http.get(f"{MANAGEMENT}overview/").data
        self.assertFalse(overview["api_enabled"])
        self.assertEqual(overview["postgresql"], "up")
        self.assertEqual(APIClient().get("/api/internal/v1/health/").status_code, 404)

    def test_non_super_admin_and_anonymous_management_access_are_rejected(self):
        self.http.force_authenticate(self.admin)
        self.assertEqual(self.http.get(f"{MANAGEMENT}clients/").status_code, 403)
        self.http.force_authenticate(user=None)
        self.assertEqual(self.http.get(f"{MANAGEMENT}clients/").status_code, 401)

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
