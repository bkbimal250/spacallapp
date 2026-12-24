import base64
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.contrib.auth.hashers import make_password
from django.urls import resolve
from django.test import Client as DjangoClient, RequestFactory, SimpleTestCase, override_settings

from .encryption import encrypt_response, wrap_key
from .filters import FilterPermissionDenied, parse_filters
from .security import authenticate, decode_cursor, encode_cursor
from .views import gateway


MASTER = base64.urlsafe_b64encode(os.urandom(32)).decode()
CURSOR = base64.urlsafe_b64encode(os.urandom(32)).decode()


@override_settings(INTERNAL_API_MASTER_KEY=MASTER, INTERNAL_API_CURSOR_SIGNING_KEY=CURSOR, DEBUG=True)
class SecurityTests(SimpleTestCase):
    def setUp(self):
        self.client_record = SimpleNamespace(
            client_id="mc_test", key_id="key-v1", encrypted_key=wrap_key(os.urandom(32)),
            policy_version=1, branch_ids=["00000000-0000-0000-0000-000000000001"],
            all_branches=False, phone_access="masked", max_date_range_days=31,
            max_page_size=50, permissions=["countries"], pk=1, revoked_at=None,
        )

    def test_aes_gcm_aad_and_decryption(self):
        payload = {"data": [{"secret": "test"}]}
        result = encrypt_response(self.client_record, payload, request_id="req", status=200)
        from .encryption import unwrap_key
        plaintext = AESGCM(unwrap_key(self.client_record.encrypted_key)).decrypt(
            base64.b64decode(result["nonce"]),
            base64.b64decode(result["ciphertext"]) + base64.b64decode(result["tag"]),
            b"1:mc_test:key-v1:req:200",
        )
        self.assertEqual(json.loads(plaintext), payload)
        with self.assertRaises(Exception):
            AESGCM(unwrap_key(self.client_record.encrypted_key)).decrypt(
                base64.b64decode(result["nonce"]),
                base64.b64decode(result["ciphertext"]) + base64.b64decode(result["tag"]),
                b"1:mc_test:key-v1:req:403",
            )

    def test_cursor_binding_and_tampering(self):
        token = encode_cursor(self.client_record, {"branch_id": ["1"]}, ["2026-01-01T00:00:00+00:00", "id"])
        self.assertEqual(decode_cursor(self.client_record, {"branch_id": ["1"]}, token)[1], "id")
        with self.assertRaises(ValueError):
            decode_cursor(self.client_record, {"branch_id": ["2"]}, token)
        with self.assertRaises(ValueError):
            decode_cursor(self.client_record, {"branch_id": ["1"]}, token + "x")
        self.client_record.policy_version += 1
        with self.assertRaises(ValueError):
            decode_cursor(self.client_record, {"branch_id": ["1"]}, token)

    def test_masked_phone_lookup_rejected(self):
        request = RequestFactory().get("/", {"phone_number": "+919876543210"})
        with self.assertRaises(FilterPermissionDenied):
            parse_filters(request.GET, self.client_record)

    @override_settings(INTERNAL_API_ENABLED=False)
    def test_disabled_gateway_does_not_authenticate_or_connect(self):
        with patch("apps.internal_api.views.authenticate") as auth, patch("apps.internal_api.views.read_response") as db:
            response = gateway(RequestFactory().get("/"), "countries")
        self.assertEqual(response.status_code, 404)
        auth.assert_not_called()
        db.assert_not_called()

    @override_settings(INTERNAL_API_ENABLED=False)
    def test_call_logs_route_is_registered_but_disabled_flag_returns_not_found(self):
        match = resolve("/api/internal/v1/call-logs/")
        self.assertIs(match.func, gateway)
        self.assertEqual(match.kwargs["endpoint"], "call-logs")
        with patch("apps.internal_api.views.read_response") as db:
            response = match.func(RequestFactory().get("/api/internal/v1/call-logs/"), **match.kwargs)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(json.loads(response.content), {"error": "not_found"})
        db.assert_not_called()

    @override_settings(INTERNAL_API_ENABLED=False, CORS_ALLOW_ALL_ORIGINS=False, CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_disabled_route_exposes_request_id_to_frontend_origin(self):
        response = DjangoClient().get(
            "/api/internal/v1/call-logs/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(response["X-Request-ID"])
        self.assertEqual(response["Access-Control-Allow-Origin"], "http://localhost:5173")
        self.assertIn("X-Request-ID", response["Access-Control-Expose-Headers"])

    def test_production_cors_preflight_and_crm_routes(self):
        from config.settings import prod

        crm = "https://crm.mastercall.in"
        with override_settings(
            CORS_ALLOW_ALL_ORIGINS=prod.CORS_ALLOW_ALL_ORIGINS,
            CORS_ALLOWED_ORIGINS=[crm],
            CORS_ALLOW_HEADERS=prod.CORS_ALLOW_HEADERS,
            MIDDLEWARE=prod.MIDDLEWARE,
            INTERNAL_API_ENABLED=False,
        ):
            http = DjangoClient()
            for path, method, headers in (
                ("/api/internal/v1/call-logs/", "GET", "x-client-id,x-api-secret"),
                ("/api/admin/internal-api/clients/", "POST", "authorization,content-type"),
                ("/api/v1/calllogs/sync/", "POST", "x-device-id,x-device-secret,content-type"),
            ):
                with self.subTest(path=path):
                    response = http.options(path, HTTP_ORIGIN=crm,
                        HTTP_ACCESS_CONTROL_REQUEST_METHOD=method,
                        HTTP_ACCESS_CONTROL_REQUEST_HEADERS=headers)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response["Access-Control-Allow-Origin"], crm)
                    self.assertTrue(set(headers.split(",")) <= set(response["Access-Control-Allow-Headers"].split(", ")))
                    denied = http.options(path, HTTP_ORIGIN="https://untrusted.example",
                        HTTP_ACCESS_CONTROL_REQUEST_METHOD=method)
                    self.assertNotIn("Access-Control-Allow-Origin", denied)
            response = http.get("/api/internal/v1/call-logs/", HTTP_ORIGIN=crm)
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response["Access-Control-Allow-Origin"], crm)
        self.assertEqual(resolve("/api/v1/calllogs/").url_name, "calllog-list")
        self.assertEqual(resolve("/api/v1/calllogs/sync/").url_name, "device-sync")

    @override_settings(INTERNAL_API_ENABLED=True)
    def test_unknown_credentials_minimal_error(self):
        with patch("apps.internal_api.views.authenticate", return_value=None), patch("apps.internal_api.views.read_response") as db:
            response = gateway(RequestFactory().get("/"), "countries")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(json.loads(response.content), {"error": "unauthorized"})
        db.assert_not_called()

    @override_settings(INTERNAL_API_ENABLED=True, DEBUG=False)
    def test_https_required(self):
        with patch("apps.internal_api.views.authenticate") as auth:
            response = gateway(RequestFactory().get("/"), "countries")
        self.assertEqual(response.status_code, 403)
        auth.assert_not_called()

    def test_valid_and_invalid_secret(self):
        self.client_record.secret_hash = make_password("a-strong-test-secret")
        self.client_record.active = True
        self.client_record.expires_at = None
        self.client_record.ip_allowlist = []
        query = RequestFactory().get("/", HTTP_X_CLIENT_ID="mc_test", HTTP_X_API_SECRET="a-strong-test-secret")
        with patch("apps.internal_api.security.APIClient.objects.filter") as filtered:
            filtered.return_value.first.return_value = self.client_record
            self.assertIs(authenticate(query), self.client_record)
            bad_query = RequestFactory().get("/", HTTP_X_CLIENT_ID="mc_test", HTTP_X_API_SECRET="invalid")
            self.assertIsNone(authenticate(bad_query))

    @override_settings(INTERNAL_API_ENABLED=True)
    def test_authenticated_failure_is_encrypted(self):
        with patch("apps.internal_api.views.authenticate", return_value=self.client_record), patch("apps.internal_api.views.check_rate", return_value=True), patch("apps.internal_api.views.read_response", side_effect=RuntimeError("private PostgreSQL error")), patch("apps.internal_api.views.APIAudit.objects.create"):
            response = gateway(RequestFactory().get("/"), "countries")
        self.assertEqual(response.status_code, 503)
        envelope = json.loads(response.content)
        self.assertTrue(envelope["encrypted"])
        self.assertNotIn("private PostgreSQL error", response.content.decode())
        self.assertEqual(response["Cache-Control"], "no-store, private")

    @override_settings(INTERNAL_API_ENABLED=True)
    def test_utc_date_filter_and_range_limit(self):
        request = RequestFactory().get("/", {"date_from": "2026-12-01", "date_to": "2026-12-02"})
        filters = parse_filters(request.GET, self.client_record)
        self.assertEqual(filters["date_from"], "2026-12-01T00:00:00+00:00")
        self.assertEqual(filters["date_to"], "2026-12-03T00:00:00+00:00")
        too_long = RequestFactory().get("/", {"date_from": "2026-01-01", "date_to": "2026-12-31"})
        with self.assertRaises(ValueError):
            parse_filters(too_long.GET, self.client_record)
