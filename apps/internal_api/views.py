import time
import uuid
import logging
from datetime import datetime

from django.conf import settings
from django.http import JsonResponse

from .encryption import encrypt_response
from .filters import mongo_query, parse_filters
from .models import APIAudit
from .mongodb import database
from .services.read_aggregates import AggregateNotReady
from .security import authenticate, check_rate, decode_cursor, encode_cursor, scope_query

logger = logging.getLogger(__name__)


def _mongodb_failure_reason(exc):
    """Map driver failures to safe, actionable categories without returning details."""
    from pymongo.errors import (
        AutoReconnect,
        ConfigurationError,
        ExecutionTimeout,
        NetworkTimeout,
        OperationFailure,
        PyMongoError,
        ServerSelectionTimeoutError,
    )

    if isinstance(exc, ConfigurationError):
        return "mongodb_configuration_invalid"
    if isinstance(exc, ExecutionTimeout):
        return "mongodb_query_timeout"
    if isinstance(exc, OperationFailure):
        if exc.code == 18:
            return "mongodb_authentication_failed"
        if exc.code == 13:
            return "mongodb_authorization_failed"
        return "mongodb_operation_failed"
    if isinstance(exc, ServerSelectionTimeoutError):
        return "mongodb_server_selection_timeout"
    if isinstance(exc, NetworkTimeout):
        return "mongodb_network_timeout"
    if isinstance(exc, AutoReconnect):
        return "mongodb_connection_lost"
    if isinstance(exc, PyMongoError):
        return "mongodb_operation_failed"
    return None


def _clean(doc, client):
    item = {k: v for k, v in doc.items() if k != "_id" and not k.endswith("_key")}
    if client.phone_access != "full":
        for field in ("phone_number", "normalized_phone_number"):
            number = item.get(field)
            if number:
                item[field] = "*" * max(0, len(number) - 4) + number[-4:]
    return item


def _page(request, client):
    try:
        size = int(request.GET.get("page_size", min(settings.INTERNAL_API_DEFAULT_PAGE_SIZE, client.max_page_size)))
    except ValueError as exc:
        raise ValueError("Invalid page_size") from exc
    if size < 1 or size > min(client.max_page_size, settings.INTERNAL_API_MAX_PAGE_SIZE):
        raise ValueError("page_size exceeds client limit")
    return size


def _list(request, client, collection, filters, query, sort_field, *, projection=None):
    size = _page(request, client)
    cursor = request.GET.get("cursor")
    if cursor:
        values = decode_cursor(client, filters, cursor)
        try:
            boundary = datetime.fromisoformat(values[0]) if sort_field.endswith("time") else values[0]
            position = {"$or": [{sort_field: {"$lt": boundary}}, {sort_field: boundary, "source_id": {"$lt": values[1]}}]}
            query = {"$and": [query, position]}
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ValueError("Invalid cursor") from exc
    docs = list(database()[collection].find(query, projection, max_time_ms=3000).sort([(sort_field, -1), ("source_id", -1)]).limit(size + 1))
    has_more = len(docs) > size
    docs = docs[:size]
    next_cursor = None
    if has_more:
        value = docs[-1][sort_field]
        next_cursor = encode_cursor(client, filters, [value.isoformat() if isinstance(value, datetime) else value, docs[-1]["source_id"]])
    return {"success": True, "data": [_clean(doc, client) for doc in docs], "pagination": {"next_cursor": next_cursor, "has_more": has_more, "page_size": size}}


def _geography(request, client, collection, filters):
    if not client.all_branches:
        # A client sees only locations associated with its authorized branches.
        field = {"countries": "country_id", "states": "state_id", "cities": "city_id", "areas": "area_id"}[collection]
        ids = database().branches.distinct(field, scope_query(client), maxTimeMS=3000)
        query = {"source_id": {"$in": ids}}
    else:
        query = {}
    parents = {"states": "country_id", "cities": "state_id", "areas": "city_id"}
    parent = parents.get(collection)
    if parent and parent in filters:
        query[parent] = {"$in": filters[parent]}
    docs = list(database()[collection].find(query, {"_id": 0}, max_time_ms=3000).sort("name", 1).limit(201))
    return {"success": True, "data": [_clean(doc, client) for doc in docs[:200]], "pagination": {"has_more": len(docs) > 200}}


def _execute(request, client, endpoint, detail):
    filters = parse_filters(request.GET, client, endpoint)
    if endpoint == "search":
        term = filters.get("search")
        if not term:
            raise ValueError("search is required")
        is_phone = term.startswith("+") or term.isdigit()
        if is_phone and client.phone_access != "full":
            from .filters import FilterPermissionDenied
            raise FilterPermissionDenied("Phone search requires full phone access")
        if is_phone and not term.startswith("+"):
            raise ValueError("Use an international + prefix for phone search")
    db = database()
    # All company-facing data reads must fail closed until the Mongo snapshot,
    # journal replay, worker signal, and reconciliation are current. The health
    # route is the sole exception so operators can inspect ping/readiness state.
    if endpoint != "health":
        from .services.read_aggregates import assert_read_ready
        assert_read_ready(db)
    if endpoint in ("countries", "states", "cities", "areas"):
        return _geography(request, client, endpoint, filters)
    if endpoint == "branches":
        query = scope_query(client)
        query["is_deleted"] = False
        for key in ("country_id", "state_id", "city_id", "area_id"):
            if key in filters:
                query[key] = {"$in": filters[key]}
        docs = list(db.branches.find(query, {"_id": 0}, max_time_ms=3000).sort("spa_name", 1).limit(201))
        return {"success": True, "data": [_clean(doc, client) for doc in docs[:200]], "pagination": {"has_more": len(docs) > 200}}
    query = mongo_query(filters, client)
    if endpoint == "call-logs":
        if detail:
            query["source_id"] = str(detail)
            doc = db.call_logs.find_one(query, {"_id": 0}, max_time_ms=3000)
            if doc is None:
                return {"success": False, "error": "not_found"}, 404
            return {"success": True, "data": _clean(doc, client)}
        return _list(request, client, "call_logs", filters, query, "call_time", projection={"_id": 0})
    if endpoint == "call-logs-summary":
        from .services.read_aggregates import summary
        return summary(db, client, filters)
    if endpoint == "unique-numbers":
        from .services.read_aggregates import unique_page
        return unique_page(db, request, client, filters, _page(request, client))
    if endpoint == "unique-numbers-history":
        if "phone_number" not in filters:
            raise ValueError("phone_number is required")
        return _list(request, client, "call_logs", filters, query, "call_time", projection={"_id": 0})
    if endpoint == "analytics-daily":
        from .services.read_aggregates import summary
        return summary(db, client, filters, daily=True)
    if endpoint == "search":
        term = filters.get("search")
        if not term:
            raise ValueError("search is required")
        key = term.casefold()
        prefix = {"$gte": key, "$lt": key + "\uffff"}
        is_phone = term.startswith("+") or term.isdigit()
        if is_phone and client.phone_access != "full":
            from .filters import FilterPermissionDenied
            raise FilterPermissionDenied("Phone search requires full phone access")
        if is_phone and not term.startswith("+"):
            raise ValueError("Use an international + prefix for phone search")
        category = request.GET.get("category")
        if category and category not in ("call_logs", "branches", "countries", "states", "cities", "areas"):
            raise ValueError("Invalid search category")
        if request.GET.get("cursor") and not category:
            raise ValueError("Select a category when paginating search")
        results = {}
        branch_query = scope_query(client)
        for field in ("country_id", "state_id", "city_id", "area_id", "branch_id"):
            if field in filters:
                values = filters[field]
                if field == "branch_id" and not client.all_branches:
                    values = list(set(values) & set(client.branch_ids))
                branch_query[field] = {"$in": values}
        if category:
            bound = {**filters, "category": category}
            if category == "call_logs":
                query["normalized_phone_number" if is_phone else "contact_name_key"] = prefix
                return _list(request, client, "call_logs", bound, query, "call_time", projection={"_id": 0})
            if is_phone:
                return {"success": True, "data": [], "pagination": {"next_cursor": None, "has_more": False}}
            if category == "branches":
                branch_query["spa_name_key"] = prefix
                branch_query["is_deleted"] = False
                return _list(request, client, "branches", bound, branch_query, "spa_name_key", projection={"_id": 0})
            field = {"countries": "country_id", "states": "state_id", "cities": "city_id", "areas": "area_id"}[category]
            ids = db.branches.distinct(field, branch_query, maxTimeMS=3000)
            return _list(request, client, category, bound, {"name_key": prefix, "source_id": {"$in": ids}}, "name_key", projection={"_id": 0})
        if is_phone:
            query["normalized_phone_number"] = prefix
            rows = db.call_logs.find(query, {"_id": 0}, max_time_ms=3000).sort([("normalized_phone_number", 1), ("call_time", -1)]).limit(20)
            results["call_logs"] = [_clean(row, client) for row in rows]
        else:
            call_query = {**query, "contact_name_key": prefix}
            rows = db.call_logs.find(call_query, {"_id": 0}, max_time_ms=3000).sort([("contact_name_key", 1), ("call_time", -1)]).limit(20)
            results["call_logs"] = [_clean(row, client) for row in rows]
            results["branches"] = [_clean(row, client) for row in db.branches.find({**branch_query, "spa_name_key": prefix, "is_deleted": False}, {"_id": 0}, max_time_ms=3000).sort("spa_name_key", 1).limit(20)]
            for collection, field in (("countries", "country_id"), ("states", "state_id"), ("cities", "city_id"), ("areas", "area_id")):
                ids = db.branches.distinct(field, branch_query, maxTimeMS=3000)
                location_query = {"name_key": prefix, "source_id": {"$in": ids}}
                results[collection] = [_clean(row, client) for row in db[collection].find(location_query, {"_id": 0}, max_time_ms=3000).sort("name_key", 1).limit(20)]
        return {"success": True, "data": results, "pagination": {"next_cursor": None, "has_more": False}}
    if endpoint == "health":
        db.command("ping")
        state = db.sync_state.find_one({"_id": "call_logs"}, {"_id": 0}, max_time_ms=3000)
        return {"success": True, "data": {"mongodb": "up", "sync": state}}
    raise ValueError("Unknown endpoint")


def gateway(request, endpoint, detail=None):
    if not settings.INTERNAL_API_ENABLED:
        return JsonResponse({"error": "not_found"}, status=404)
    started = time.monotonic()
    if not settings.DEBUG and not request.is_secure():
        return JsonResponse({"error": "https_required"}, status=403)
    client = authenticate(request)
    if client is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    request_id = uuid.uuid4()
    status = 200
    last_synced_at = None
    try:
        if request.method != "GET":
            status, payload = 405, {"success": False, "error": "method_not_allowed"}
        elif endpoint not in client.permissions:
            status, payload = 403, {"success": False, "error": "forbidden"}
        elif not check_rate(client):
            status, payload = 429, {"success": False, "error": "rate_limited"}
        else:
            result = _execute(request, client, endpoint, detail)
            payload, status = result if isinstance(result, tuple) else (result, 200)
            state = database().sync_state.find_one({"_id": "journal"}, {"last_synced_at": 1, "_id": 0}, max_time_ms=3000)
            if state:
                last_synced_at = state.get("last_synced_at")
    except PermissionError as exc:
        status, payload = 403, {"success": False, "error": str(exc)}
    except ValueError as exc:
        status, payload = 400, {"success": False, "error": str(exc)}
    except AggregateNotReady as exc:
        status, payload = 503, {"success": False, "error": "aggregate_not_ready", "reason": exc.reason}
    except Exception as exc:
        from django.core.exceptions import ImproperlyConfigured
        if isinstance(exc, ImproperlyConfigured):
            reason = "mongodb_not_configured" if not settings.INTERNAL_MONGODB_URI else "internal_api_configuration_incomplete"
        else:
            reason = _mongodb_failure_reason(exc) or "internal_api_operation_failed"
        logger.error("Internal API request failed request_id=%s endpoint=%s reason=%s exception=%s", request_id, endpoint, reason, type(exc).__name__)
        status, payload = 503, {"success": False, "error": "service_unavailable", "reason": reason}
    payload["meta"] = {"request_id": str(request_id), "last_synced_at": last_synced_at}
    try:
        encrypted = encrypt_response(client, payload, request_id=request_id, status=status)
    except Exception as exc:
        # Fail closed: a missing key must never expose a plaintext payload.
        logger.error("Internal API response encryption failed request_id=%s client_id=%s exception=%s", request_id, client.client_id, type(exc).__name__)
        return JsonResponse({"error": "service_unavailable", "reason": "response_encryption_unavailable"}, status=503)
    response = JsonResponse(encrypted, status=status)
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    response["X-Content-Type-Options"] = "nosniff"
    response["X-Request-ID"] = str(request_id)
    try:
        APIAudit.objects.create(client=client, request_id=request_id, endpoint=endpoint, status=status, duration_ms=int((time.monotonic() - started) * 1000))
    except Exception:
        pass
    return response
