
import logging
import time
import uuid

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.http import JsonResponse

from .encryption import encrypt_response
from .models import APIAudit
from .security import authenticate, check_rate
from .services.postgres import execute


logger = logging.getLogger(__name__)


def read_response(request, client, endpoint, detail):
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SELECT set_config('statement_timeout', %s, true)",
                           [str(settings.INTERNAL_API_STATEMENT_TIMEOUT_MS)])
        return execute(request, client, endpoint, detail)


def failure_reason(exc):
    cause = exc.__cause__
    if getattr(cause, "pgcode", None) == "57014" or getattr(cause, "sqlstate", None) == "57014":
        return "postgresql_query_timeout"
    return "postgresql_unavailable" if isinstance(exc, DatabaseError) else "internal_api_operation_failed"


@transaction.non_atomic_requests
def gateway(request, endpoint, detail=None):
    if not settings.INTERNAL_API_ENABLED:
        return JsonResponse({"error": "not_found"}, status=404)
    if not settings.DEBUG and not request.is_secure():
        return JsonResponse({"error": "https_required"}, status=403)
    started = time.monotonic()
    try:
        client = authenticate(request)
    except DatabaseError as exc:
        logger.error("Internal API authentication store unavailable (%s)", type(exc).__name__)
        return JsonResponse({"error": "service_unavailable", "reason": failure_reason(exc)}, status=503)
    if client is None:
        return JsonResponse({"error": "unauthorized"}, status=401)

    request_id = uuid.uuid4()
    try:
        if request.method != "GET":
            status, payload = 405, {"success": False, "error": "method_not_allowed"}
        elif endpoint not in client.permissions:
            status, payload = 403, {"success": False, "error": "forbidden"}
        elif not check_rate(client):
            status, payload = 429, {"success": False, "error": "rate_limited"}
        else:
            result = read_response(request, client, endpoint, detail)
            payload, status = result if isinstance(result, tuple) else (result, 200)
    except PermissionError as exc:
        status, payload = 403, {"success": False, "error": str(exc)}
    except ValueError as exc:
        status, payload = 400, {"success": False, "error": str(exc)}
    except Exception as exc:
        status, payload = 503, {"success": False, "error": "service_unavailable", "reason": failure_reason(exc)}
        logger.error("Internal API request failed request_id=%s endpoint=%s reason=%s exception=%s",
                     request_id, endpoint, payload["reason"], type(exc).__name__)
    payload["meta"] = {"request_id": str(request_id), "last_synced_at": None}
    try:
        response = JsonResponse(encrypt_response(client, payload, request_id=request_id, status=status), status=status)
    except Exception as exc:
        logger.error("Internal API encryption failed request_id=%s exception=%s", request_id, type(exc).__name__)
        status = 503
        response = JsonResponse({"error": "service_unavailable", "reason": "response_encryption_unavailable"}, status=status)
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Request-ID"] = str(request_id)
    if status == 405:
        response["Allow"] = "GET"
    # Operational metadata persists outside the read-only business transaction.
    try:
        APIAudit.objects.create(client=client, request_id=request_id, endpoint=endpoint, status=status,
                                duration_ms=int((time.monotonic() - started) * 1000))
    except DatabaseError as exc:
        logger.warning("Internal API audit write failed request_id=%s exception=%s", request_id, type(exc).__name__)
    return response
