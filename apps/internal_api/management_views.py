import ipaddress
import uuid

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from kombu.exceptions import OperationalError

from apps.common.permissions import IsSuperAdmin
from .models import APIAudit, APIClient, APISecurityAudit, ChangeEvent, SyncControl, SyncHeartbeat
from .security import issue_encryption_key, issue_secret
from .services.worker_control import CONTROL_ACTIONS, SyncControlError, change_control


ENDPOINTS = {"countries", "states", "cities", "areas", "branches", "call-logs", "call-logs-summary", "unique-numbers", "unique-numbers-history", "search", "analytics-daily", "health"}


def public_client(client):
    return {field: getattr(client, field) for field in (
        "client_id", "name", "active", "expires_at", "permissions", "all_branches", "branch_ids",
        "phone_access", "ip_allowlist", "rate_limit_per_minute", "max_page_size",
        "max_date_range_days", "key_id", "policy_version", "created_at", "revoked_at", "revoked_by",
        "revocation_reason",
    )}


def validate_policy(data):
    fields = {}
    if "name" in data:
        name = str(data["name"]).strip()
        if not 1 <= len(name) <= 160:
            raise ValueError("Invalid name")
        fields["name"] = name
    if "permissions" in data:
        values = data["permissions"]
        if not isinstance(values, list) or any(value not in ENDPOINTS for value in values):
            raise ValueError("Invalid permissions")
        fields["permissions"] = list(set(values))
    if "branch_ids" in data:
        values = data["branch_ids"]
        if not isinstance(values, list) or len(values) > 1000:
            raise ValueError("Invalid branch_ids")
        fields["branch_ids"] = [str(uuid.UUID(str(value))) for value in values]
    if "all_branches" in data:
        if not isinstance(data["all_branches"], bool):
            raise ValueError("Invalid all_branches")
        fields["all_branches"] = data["all_branches"]
    if "active" in data:
        if not isinstance(data["active"], bool):
            raise ValueError("Invalid active")
        fields["active"] = data["active"]
    if "phone_access" in data:
        if data["phone_access"] not in ("masked", "full"):
            raise ValueError("Invalid phone_access")
        fields["phone_access"] = data["phone_access"]
    if "ip_allowlist" in data:
        values = data["ip_allowlist"]
        if not isinstance(values, list) or len(values) > 50:
            raise ValueError("Invalid ip_allowlist")
        fields["ip_allowlist"] = [str(ipaddress.ip_network(value, strict=False)) for value in values]
    for key in ("rate_limit_per_minute", "max_page_size", "max_date_range_days"):
        if key in data:
            value = data[key]
            if type(value) is not int or not 1 <= value <= (10000 if key == "rate_limit_per_minute" else 366):
                raise ValueError(f"Invalid {key}")
            fields[key] = value
    if "expires_at" in data:
        from datetime import datetime
        value = data["expires_at"]
        if value is not None and not isinstance(value, str):
            raise ValueError("Invalid expires_at")
        fields["expires_at"] = datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
        if fields["expires_at"] and not timezone.is_aware(fields["expires_at"]):
            raise ValueError("expires_at must include timezone")
    return fields


class ManagementBase(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)

    def audit(self, request, client, action, metadata=None):
        APISecurityAudit.objects.create(actor_id=str(request.user.pk), client=client, action=action, metadata=metadata or {})

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store, private"
        response["Pragma"] = "no-cache"
        return response


class ClientsView(ManagementBase):
    def get(self, request):
        return Response({"results": [public_client(client) for client in APIClient.objects.order_by("name")[:500]]})

    def post(self, request):
        try:
            fields = validate_policy(request.data)
        except (ValueError, TypeError) as exc:
            return Response({"error": str(exc)}, status=400)
        if "name" not in fields:
            return Response({"error": "name is required"}, status=400)
        with transaction.atomic():
            client = APIClient.objects.create(**fields)
            secret = issue_secret(client)
            key = issue_encryption_key(client)
            self.audit(request, client, "create")
        return Response({"client": public_client(client), "api_secret": secret, "encryption_key_base64": key}, status=201)


class ClientView(ManagementBase):
    def _get(self, client_id):
        try:
            return APIClient.objects.get(client_id=client_id)
        except APIClient.DoesNotExist as exc:
            raise Http404 from exc

    def get(self, request, client_id):
        return Response(public_client(self._get(client_id)))

    def patch(self, request, client_id):
        client = self._get(client_id)
        try:
            fields = validate_policy(request.data)
        except (ValueError, TypeError) as exc:
            return Response({"error": str(exc)}, status=400)
        if client.revoked_at and fields.get("active") is True:
            return Response({"error": "Revoked clients cannot be re-enabled; create a new client"}, status=409)
        with transaction.atomic():
            for key, value in fields.items():
                setattr(client, key, value)
            client.policy_version += 1
            client.save(update_fields=[*fields, "policy_version", "updated_at"])
            self.audit(request, client, "update_policy")
        return Response(public_client(client))


class RotateView(ClientView):
    def post(self, request, client_id, kind):
        client = self._get(client_id)
        if client.revoked_at:
            return Response({"error": "Revoked clients cannot rotate credentials"}, status=409)
        if kind == "secret":
            with transaction.atomic():
                secret = issue_secret(client)
                self.audit(request, client, "rotate_secret")
            return Response({"api_secret": secret})
        if kind == "key":
            with transaction.atomic():
                key = issue_encryption_key(client)
                self.audit(request, client, "rotate_key")
            return Response({"encryption_key_base64": key, "key_id": client.key_id})
        raise Http404


class RevokeView(ClientView):
    def post(self, request, client_id):
        client = self._get(client_id)
        reason = str(request.data.get("reason", "")).strip()
        if len(reason) > 240:
            return Response({"error": "reason must be 240 characters or fewer"}, status=400)
        if client.revoked_at:
            return Response(public_client(client))
        with transaction.atomic():
            client.active = False
            client.revoked_at = timezone.now()
            client.revoked_by = str(request.user.pk)
            client.revocation_reason = reason
            client.policy_version += 1
            client.save(update_fields=["active", "revoked_at", "revoked_by", "revocation_reason", "policy_version", "updated_at"])
            self.audit(request, client, "revoke", {"reason": reason})
        return Response(public_client(client))


class OverviewView(ManagementBase):
    def get(self, request):
        from datetime import datetime, time, timedelta
        start = timezone.make_aware(datetime.combine(timezone.localdate(), time.min))
        end = start + timedelta(days=1)
        query = APIAudit.objects.filter(created_at__gte=start, created_at__lt=end)
        stats = query.aggregate(requests=Count("id"), successes=Count("id", filter=Q(status__lt=400)), failures=Count("id", filter=Q(status__gte=400)), average_ms=Avg("duration_ms"))
        p95 = None
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) FROM internal_api_apiaudit WHERE created_at >= %s AND created_at < %s", [start, end])
                p95 = cursor.fetchone()[0]
        live_clients = APIClient.objects.filter(active=True, revoked_at__isnull=True)
        return Response({
            "clients": APIClient.objects.count(),
            "active_clients": live_clients.filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())).count(),
            "disabled_clients": APIClient.objects.filter(active=False, revoked_at__isnull=True).count(),
            "expired_clients": live_clients.filter(expires_at__lte=timezone.now()).count(),
            "revoked_clients": APIClient.objects.filter(revoked_at__isnull=False).count(),
            "p95_ms": p95, **stats,
        })


class AuditView(ManagementBase):
    def get(self, request):
        from datetime import datetime, timedelta
        query = APIAudit.objects.select_related("client").order_by("-id")
        if request.GET.get("client_id"):
            query = query.filter(client__client_id=request.GET["client_id"])
        if request.GET.get("status"):
            try:
                query = query.filter(status=int(request.GET["status"]))
            except ValueError:
                return Response({"error": "Invalid status"}, status=400)
        if request.GET.get("endpoint"):
            query = query.filter(endpoint=request.GET["endpoint"][:120])
        if request.GET.get("request_id"):
            try:
                query = query.filter(request_id=uuid.UUID(request.GET["request_id"]))
            except ValueError:
                return Response({"error": "Invalid request_id"}, status=400)
        try:
            if request.GET.get("min_duration_ms"):
                query = query.filter(duration_ms__gte=max(0, int(request.GET["min_duration_ms"])))
            if request.GET.get("date_from"):
                query = query.filter(created_at__gte=timezone.make_aware(datetime.strptime(request.GET["date_from"], "%Y-%m-%d")))
            if request.GET.get("date_to"):
                query = query.filter(created_at__lt=timezone.make_aware(datetime.strptime(request.GET["date_to"], "%Y-%m-%d")) + timedelta(days=1))
            if request.GET.get("cursor"):
                query = query.filter(id__lt=int(request.GET["cursor"]))
        except ValueError:
            return Response({"error": "Invalid audit filter"}, status=400)
        rows = list(query[:101])
        has_more = len(rows) > 100
        rows = rows[:100]
        security = APISecurityAudit.objects.select_related("client").order_by("-created_at")[:100]
        return Response({"results": [{"request_id": row.request_id, "client_id": row.client.client_id if row.client else None, "endpoint": row.endpoint, "status": row.status, "duration_ms": row.duration_ms, "created_at": row.created_at} for row in rows], "next_cursor": str(rows[-1].pk) if has_more else None, "security": [{"request_id": row.request_id, "actor_id": row.actor_id, "client_id": row.client.client_id if row.client else None, "action": row.action, "metadata": row.metadata, "created_at": row.created_at} for row in security]})


class SyncView(ManagementBase):
    def get(self, request):
        control = SyncControl.objects.filter(pk=1).first()
        heartbeat = SyncHeartbeat.objects.filter(pk=1).first()
        now = timezone.now()
        pending_query = ChangeEvent.objects.filter(processed_at__isnull=True)
        pending_events = pending_query.count()
        oldest_pending = pending_query.order_by("created_at").values_list("created_at", flat=True).first()
        lag_seconds = max(0, int((now - oldest_pending).total_seconds())) if oldest_pending else 0
        failed_events = list(pending_query.filter(attempt_count__gt=0).order_by("-last_attempt_at", "id").values(
            "id", "entity", "action", "source_id", "created_at", "last_attempt_at", "attempt_count", "last_error_code",
        )[:50])
        payload = {
            "api_enabled": bool(settings.INTERNAL_API_ENABLED),
            "configured": settings.INTERNAL_SYNC_ENABLED,
            "control_exists": control is not None,
            "capture_enabled": bool(control and control.enabled),
            "paused": bool(not control or control.paused),
            "pending_events": pending_events,
            "sync_lag_seconds": lag_seconds,
            "failed_event_count": pending_query.filter(attempt_count__gt=0).count(),
            "failed_events": failed_events,
            "mongodb": "not_configured" if not settings.INTERNAL_MONGODB_URI else "unreachable",
            "mongodb_reason": "uri_missing" if not settings.INTERNAL_MONGODB_URI else "connection_failed",
            "mongodb_state_error": None,
            "sync_state": None, "snapshot_state": None, "reconcile_state": None,
            "worker_heartbeat": None,
        }
        if heartbeat:
            heartbeat_age = max(0, int((now - heartbeat.last_seen_at).total_seconds())) if heartbeat.last_seen_at else None
            payload["worker_heartbeat"] = {
                "task_name": heartbeat.task_name,
                "last_seen_at": heartbeat.last_seen_at,
                "last_success_at": heartbeat.last_success_at,
                "last_error_code": heartbeat.last_error_code,
                "last_processed_count": heartbeat.last_processed_count,
                "last_lag_seconds": heartbeat.last_lag_seconds,
                "age_seconds": heartbeat_age,
                "fresh": heartbeat_age is not None and heartbeat_age <= max(60, settings.INTERNAL_SYNC_INTERVAL_SECONDS * 3),
            }
        try:
            from .mongodb import database, validate_config
            from django.core.exceptions import ImproperlyConfigured
            try:
                validate_config()
            except ImproperlyConfigured:
                payload["mongodb"] = "not_configured"
                payload["mongodb_reason"] = "configuration_incomplete_or_invalid"
                raise
            db = database()
            db.command("ping")
            payload["mongodb"] = "up"
            payload["mongodb_reason"] = "reachable"
            payload["sync_state"] = db.sync_state.find_one({"_id": "journal"}, {"_id": 0})
            snapshot = db.sync_state.find_one({"_id": "call_logs"}, {"_id": 0, "lease_owner": 0, "lease_until": 0})
            if snapshot:
                total = int(snapshot.get("source_total", 0))
                calls_done = int(snapshot.get("processed", 0))
                snapshot["calls_percent"] = min(100, round(calls_done * 100 / total)) if total else (100 if snapshot.get("phase") in ("days", "unique", "complete") else None)
                snapshot["calls_total"] = total
                snapshot["calls_processed"] = calls_done
                snapshot["daily_rollups_processed"] = int(snapshot.get("aggregated_days", 0))
                snapshot["unique_rollups_processed"] = int(snapshot.get("aggregated_numbers", 0))
                snapshot["complete"] = snapshot.get("phase") == "complete" and bool(snapshot.get("snapshot_complete_at"))
            payload["snapshot_state"] = snapshot
            payload["reconcile_state"] = db.sync_state.find_one({"_id": "reconcile"}, {"_id": 0})
        except Exception as exc:
            if payload["mongodb"] == "up":
                payload["mongodb_state_error"] = type(exc).__name__
        reconcile = payload["reconcile_state"]
        if reconcile and reconcile.get("checked_at"):
            reconcile_age = max(0, int((now - reconcile["checked_at"]).total_seconds()))
            reconcile["age_seconds"] = reconcile_age
            reconcile["fresh"] = reconcile_age <= max(900, settings.INTERNAL_SYNC_INTERVAL_SECONDS * 10)
        heartbeat_status = payload["worker_heartbeat"]
        if payload["mongodb"] != "up":
            readiness = "unavailable"
            reason = "mongodb_unconfigured" if payload["mongodb"] == "not_configured" else "mongodb_unreachable"
        elif payload["mongodb_state_error"]:
            readiness = "unavailable"
            reason = "mongodb_sync_state_unavailable"
        elif not payload["configured"] or not payload["capture_enabled"] or payload["paused"]:
            readiness = "not_ready"
            reason = "synchronization_disabled_or_paused"
        elif not payload["snapshot_state"] or not payload["snapshot_state"].get("complete"):
            readiness = "not_ready"
            reason = "historical_snapshot_incomplete"
        elif pending_events:
            readiness = "not_ready"
            reason = "journal_backlog"
        elif not heartbeat_status or not heartbeat_status["fresh"] or heartbeat_status["last_error_code"]:
            readiness = "unverified"
            reason = "worker_heartbeat_missing_stale_or_failed"
        elif not reconcile or not reconcile.get("sweep_completed_at") or not reconcile.get("fresh"):
            readiness = "unverified"
            reason = "reconciliation_unavailable_or_stale"
        elif any(reconcile.get(field, 0) for field in ("missing", "stale", "sweep_missing", "sweep_stale")):
            readiness = "not_ready"
            reason = "reconciliation_gaps"
        else:
            readiness = "ready"
            reason = "snapshot_journal_and_reconciliation_verified"
        payload["aggregate_readiness"] = {"state": readiness, "reason": reason}
        return Response(payload)

    def post(self, request):
        action = request.data.get("action")
        if action not in (*CONTROL_ACTIONS, "trigger"):
            return Response({"error": "Invalid action"}, status=400)
        if action in CONTROL_ACTIONS:
            try:
                control = change_control(action)
            except SyncControlError as exc:
                return Response({"error": str(exc)}, status=409)
        else:
            control = SyncControl.objects.filter(pk=1, enabled=True, paused=False).first()
            if not settings.INTERNAL_SYNC_ENABLED or not control:
                return Response({"error": "Configure sync, enable capture and resume replay first"}, status=409)
            try:
                from .mongodb import database
                snapshot = database().sync_state.find_one({"_id": "call_logs", "phase": "complete", "snapshot_complete_at": {"$type": "date"}}, {"_id": 1}, max_time_ms=3000)
            except Exception:
                return Response({"error": "Could not verify the MongoDB snapshot"}, status=503)
            if not snapshot:
                return Response({"error": "Complete the historical snapshot before replaying the journal"}, status=409)
            from .tasks import incremental_sync
            try:
                incremental_sync.apply_async(queue=settings.INTERNAL_SYNC_QUEUE, expires=120)
            except OperationalError:
                return Response({"error": "The synchronization message broker is unavailable"}, status=503)
        self.audit(request, None, f"sync_{action}")
        return Response({"action": action, "capture_enabled": control.enabled, "paused": control.paused})


class BranchChoicesView(ManagementBase):
    def get(self, request):
        import re
        from apps.branches.models import Branch
        rows = Branch.objects.filter(is_deleted=False).select_related("location_state", "location_city", "location_area").order_by("spa_name")[:5001]
        result = []
        for branch in rows:
            state, city, area = branch.location_state, branch.location_city, branch.location_area
            result.append({
                "id": str(branch.pk), "name": branch.spa_name,
                "country_id": re.sub(r"[^a-z0-9]+", "-", state.country.casefold()).strip("-") if state and state.country else "",
                "state_id": str(state.pk) if state else "",
                "city_id": str(city.pk) if city else "",
                "area_id": str(area.pk) if area else "",
                "country": state.country if state else "",
                "state": state.name if state else branch.state,
                "city": city.name if city else branch.city,
                "area": area.name if area else branch.area,
            })
        return Response({"results": result[:5000], "has_more": len(result) > 5000})
