from datetime import datetime, timedelta, timezone
from uuid import UUID

from django.conf import settings
from django.contrib.postgres.aggregates import ArrayAgg
from django.db.models import Case, CharField, Count, F, Func, Max, Min, Q, Sum, Value, When
from django.db.models.functions import Concat, Length, Lower, TruncDate
from django.db.models.lookups import LessThan

from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.locations.models import Area, City, State

from ..filters import FilterPermissionDenied, country_id, normalize_phone, parse_filters
from ..security import decode_cursor, encode_cursor


KINDS = ("incoming", "outgoing", "missed", "rejected")
LOCATIONS = {
    "states": (State, "location_state_id", "country_id"),
    "cities": (City, "location_city_id", "state_id"),
    "areas": (Area, "location_area_id", "city_id"),
}
LOCATION_FIELDS = {
    "branch_id": "pk", "state_id": "location_state_id", "city_id": "location_city_id",
    "area_id": "location_area_id", "country_id": "country_slug",
}
BRANCH_RELATIONS = ("location_state", "location_city", "location_area")


def country_slug(field):
    normalized = Func(Lower(field), Value("[^a-z0-9]+"), Value("-"), Value("g"),
                      function="regexp_replace", output_field=CharField())
    return Func(normalized, Value("-"), function="btrim", output_field=CharField())


def phone_digits():
    # Keep this expression identical to the PostgreSQL call_api_phone_time_idx index.
    return Func(F("phone_number"), Value("[^0-9]"), Value(""), Value("g"),
                function="regexp_replace", output_field=CharField())


def normalized_calls(query):
    country = "branch__location_state__country"
    digits = Func(F("phone_number"), Value("+ ()-"), Value(""), function="translate", output_field=CharField())
    query = query.alias(digits=digits, digits_length=Length(digits))
    international = When(phone_number__startswith="+", digits_length__range=(8, 15),
                         then=Concat(Value("+"), F("digits")))
    indian_local = When(digits__regex=r"^[6789]", digits_length=10, **{country: "India"},
                       then=Concat(Value("+91"), F("digits")))
    return query.annotate(number=Case(
        When(phone_number__regex=r"^\+?[0-9 ()-]+$", then=Case(international, indian_local)),
        output_field=CharField(),
    ))


def mask(value, client):
    if value and client.phone_access != "full":
        return "*" * max(0, len(value) - 4) + value[-4:]
    return value


def branches_for(client, filters, *, active_only=True):
    query = Branch.all_objects.order_by()
    if active_only:
        query = query.filter(is_deleted=False)
    if not client.all_branches:
        query = query.filter(pk__in=client.branch_ids)
    if "country_id" in filters:
        query = query.alias(country_slug=country_slug("location_state__country"))
    for parameter, field in LOCATION_FIELDS.items():
        if parameter in filters:
            query = query.filter(**{field + "__in": filters[parameter]})
    return query


def call_queryset(client, filters, *, aggregates=False):
    query = CallLog.objects.order_by()
    if aggregates or any(key in filters for key in LOCATION_FIELDS if key != "branch_id"):
        scope = branches_for(client, filters, active_only=aggregates)
        query = query.filter(branch_id__in=scope.values("pk"))
    else:
        if not client.all_branches:
            query = query.filter(branch_id__in=client.branch_ids)
        if "branch_id" in filters:
            query = query.filter(branch_id__in=filters["branch_id"])
    if "date_from" in filters:
        query = query.filter(call_time__gte=datetime.fromisoformat(filters["date_from"]),
                             call_time__lt=datetime.fromisoformat(filters["date_to"]))
    if "call_type" in filters:
        query = query.filter(call_type=filters["call_type"])
    if phone := filters.get("phone_number"):
        candidates = [phone[1:]]
        if phone.startswith("+91") and len(phone) == 13:
            candidates.append(phone[3:])
        query = normalized_calls(query.alias(indexed_digits=phone_digits())).filter(
            indexed_digits__in=candidates, number=phone,
        )
    return query


def bounded_window(filters, client):
    if "date_from" in filters:
        return filters
    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    start = end - timedelta(days=min(7, client.max_date_range_days))
    return {**filters, "date_from": start.isoformat(), "date_to": end.isoformat()}


def branch_document(branch):
    state, city, area = (getattr(branch, relation) for relation in BRANCH_RELATIONS)
    country = state.country if state else None
    return {
        "source_id": str(branch.pk), "branch_id": str(branch.pk), "spa_name": branch.spa_name,
        "code": branch.code, "country_id": country_id(country) if country else None, "country_name": country,
        "state_id": str(state.pk) if state else None, "state_name": state.name if state else branch.state,
        "city_id": str(city.pk) if city else None, "city_name": city.name if city else branch.city,
        "area_id": str(area.pk) if area else None, "area_name": area.name if area else branch.area,
        "is_active": branch.is_active, "is_deleted": branch.is_deleted,
    }


def call_document(call, client):
    geo = {"branch_id": None}
    if call.branch_id:
        geo = branch_document(call.branch)
        geo = {key: value for key, value in geo.items() if key.endswith(("_id", "_name")) and key not in ("source_id", "spa_name")}
    return {
        "source_id": str(call.pk), **geo, "branch_name": call.branch.spa_name if call.branch_id else None,
        "phone_number": mask(call.phone_number, client),
        "normalized_phone_number": mask(normalize_phone(call.phone_number, geo.get("country_name")), client),
        "contact_id": str(call.contact_id) if call.contact_id else None,
        "contact_name": call.contact.name if call.contact_id else None,
        "call_type": call.call_type, "duration_seconds": call.duration, "call_time": call.call_time,
        "source_updated_at": call.updated_at, "synced_at": None,
    }


def geography_queryset(client, category, filters, *, search=False):
    scope = branches_for(client, filters if search else {})
    if category == "countries":
        query = State.objects.filter(is_deleted=False).order_by()
        if search or not client.all_branches:
            query = query.filter(pk__in=scope.values("location_state_id"))
        return query.values_list("country", flat=True).distinct()
    model, branch_field, parent = LOCATIONS[category]
    query = model.objects.filter(is_deleted=False).order_by()
    if search or not client.all_branches:
        query = query.filter(pk__in=scope.values(branch_field))
    if parent in filters and not search:
        if category == "states":
            query = query.alias(country_key=country_slug("country")).filter(country_key__in=filters[parent])
        else:
            query = query.filter(**{parent + "__in": filters[parent]})
    return query


def location_document(row, category):
    if category == "countries":
        return {"source_id": country_id(row), "name": row}
    result = {"source_id": str(row.pk), "name": row.name}
    if category == "states":
        result.update(country_id=country_id(row.country), country_name=row.country)
    else:
        field = LOCATIONS[category][2]
        result[field] = str(getattr(row, field))
    return result


def page_size(request, client):
    try:
        size = int(request.GET.get("page_size", min(settings.INTERNAL_API_DEFAULT_PAGE_SIZE, client.max_page_size)))
    except ValueError as exc:
        raise ValueError("Invalid page_size") from exc
    if not 1 <= size <= min(client.max_page_size, settings.INTERNAL_API_MAX_PAGE_SIZE):
        raise ValueError("page_size exceeds client limit")
    return size


def cursor_values(request, client, binding, first, second):
    token = request.GET.get("cursor")
    if not token:
        return None
    try:
        left, right = decode_cursor(client, binding, token)
        return first(left), second(right)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError("Invalid cursor") from exc


def page(rows, size, client, binding, position, serialize):
    more = len(rows) > size
    rows = rows[:size]
    return {
        "success": True, "data": [serialize(row) for row in rows],
        "pagination": {"next_cursor": encode_cursor(client, binding, position(rows[-1])) if more else None,
                       "has_more": more, "page_size": size},
    }


def keyset(query, sort, tie, boundary):
    if boundary is not None:
        row = Func(F(sort), F(tie), function="ROW", output_field=CharField())
        last = Func(Value(boundary[0]), Value(boundary[1]), function="ROW", output_field=CharField())
        query = query.filter(LessThan(row, last))
    return query.order_by("-" + sort, "-" + tie)


def call_page(request, client, query, binding):
    size = page_size(request, client)
    boundary = cursor_values(request, client, binding, datetime.fromisoformat, UUID)
    rows = list(keyset(query, "call_time", "pk", boundary).select_related(
        "contact", "branch", *("branch__" + field for field in BRANCH_RELATIONS)
    )[:size + 1])
    return page(rows, size, client, binding, lambda row: [row.call_time.isoformat(), str(row.pk)],
                lambda row: call_document(row, client))


def grouped_numbers(query):
    return normalized_calls(query).filter(number__isnull=False).values("number").annotate(
        total_calls=Count("pk"), total_duration_seconds=Sum("duration"),
        first_call_time=Min("call_time"), last_call_time=Max("call_time"),
        branches=ArrayAgg("branch_id", distinct=True, ordering="branch_id"), contact_name=Max("contact__name"),
        **{kind + "_calls": Count("pk", filter=Q(call_type=kind)) for kind in KINDS},
    )


def number_page(request, client, query, filters):
    size = page_size(request, client)
    binding = {**filters, "endpoint": "unique-numbers", "sort": "last_call_time,number:desc"}
    boundary = cursor_values(request, client, binding, datetime.fromisoformat, str)

    def serialize(row):
        return {**{key: value for key, value in row.items() if key not in ("number", "branches")},
                "branches": [str(branch) for branch in row["branches"]],
                "unique_branch_count": len(row["branches"]), "phone_number": mask(row["number"], client)}

    # Aggregate cursor comparisons belong in HAVING. Apply the number tie-break after grouping.
    numbers = grouped_numbers(query)
    if boundary:
        stamp, number = boundary
        numbers = numbers.filter(Q(last_call_time__lt=stamp) | Q(last_call_time=stamp, number__lt=number))
    rows = list(numbers.order_by("-last_call_time", "-number")[:size + 1])
    return page(rows, size, client, binding, lambda row: [row["last_call_time"].isoformat(), row["number"]], serialize)


def summary(query, filters, *, daily=False):
    if daily:
        rows = query.filter(call_type__in=KINDS).annotate(date=TruncDate("call_time", tzinfo=timezone.utc)).values("date")
        return {"success": True, "data": list(rows.annotate(calls=Count("pk")).order_by("date"))}
    kinds = [filters["call_type"]] if "call_type" in filters else KINDS
    by_type = {kind: {"calls": 0, "duration_seconds": 0} for kind in kinds}
    for row in query.filter(call_type__in=kinds).values("call_type").annotate(calls=Count("pk"), duration_seconds=Sum("duration")):
        by_type[row.pop("call_type")] = row
    return {"success": True, "data": {"by_type": by_type}}


def capped(query, serialize):
    rows = list(query[:201])
    return {"success": True, "data": [serialize(row) for row in rows[:200]], "pagination": {"has_more": len(rows) > 200}}


def search(request, client, filters):
    term = filters.get("search")
    if not term:
        raise ValueError("search is required")
    is_phone = term.startswith("+") or term.isdigit()
    if is_phone and client.phone_access != "full":
        raise FilterPermissionDenied("Phone search requires full phone access")
    if is_phone and (not term.startswith("+") or not term[1:].isascii() or not term[1:].isdigit()):
        raise ValueError("Use an international + prefix for phone search")
    category = request.GET.get("category")
    categories = ("call_logs", "branches", "countries", *LOCATIONS)
    if category and category not in categories:
        raise ValueError("Invalid search category")
    if request.GET.get("cursor") and not category:
        raise ValueError("Select a category when paginating search")
    if is_phone and category and category != "call_logs":
        return {"success": True, "data": [], "pagination": {"next_cursor": None, "has_more": False}}
    results = {}
    for kind in ([category] if category else (["call_logs"] if is_phone else categories)):
        binding = {**filters, "category": kind}
        if kind == "call_logs":
            binding = bounded_window(binding, client)
            query = call_queryset(client, binding)
            query = (normalized_calls(query).filter(number__startswith=term) if is_phone else
                     query.filter(contact__name__istartswith=term))
            if category:
                return call_page(request, client, query, binding)
            rows = query.select_related("contact", "branch", *("branch__" + field for field in BRANCH_RELATIONS))
            results[kind] = [call_document(row, client) for row in rows.order_by("-call_time", "-pk")[:20]]
            continue
        if kind == "branches":
            query = branches_for(client, filters).filter(spa_name__istartswith=term).select_related(*BRANCH_RELATIONS)
            sort, field, tie, serialize = "sort_name", "spa_name", "pk", branch_document
        else:
            query = geography_queryset(client, kind, filters, search=True)
            field = "country" if kind == "countries" else "name"
            query = query.filter(**{field + "__istartswith": term})
            sort, tie = "sort_name", "country" if kind == "countries" else "pk"
            serialize = lambda row, kind=kind: location_document(row, kind)
        query = query.annotate(**{sort: Lower(field)})
        if kind == "countries":
            # One representative state per country, with country itself as the stable tie-break.
            query = query.values("country", sort).distinct()
            position = lambda row: [row[sort], row["country"]]
            serialize = lambda row: location_document(row["country"], "countries")
        else:
            position = lambda row: [row.sort_name, str(row.pk)]
        if category:
            size = page_size(request, client)
            boundary = cursor_values(request, client, binding, str, str if kind == "countries" else UUID)
            return page(list(keyset(query, sort, tie, boundary)[:size + 1]), size, client, binding, position, serialize)
        results[kind] = [serialize(row) for row in query.order_by(sort, tie)[:20]]
    return {"success": True, "data": results, "pagination": {"next_cursor": None, "has_more": False}}


def execute(request, client, endpoint, detail):
    filters = parse_filters(request.GET, client, endpoint)
    if endpoint in ("countries", *LOCATIONS):
        rows = geography_queryset(client, endpoint, filters)
        rows = rows.order_by("country") if endpoint == "countries" else rows.order_by("name", "pk")
        return capped(rows, lambda row: location_document(row, endpoint))
    if endpoint == "branches":
        rows = branches_for(client, filters).select_related(*BRANCH_RELATIONS).order_by("spa_name", "pk")
        return capped(rows, branch_document)
    if endpoint == "search":
        return search(request, client, filters)
    if endpoint == "health":
        return {"success": True, "data": {"postgresql": "up", "mongodb": None, "sync": None}}
    if endpoint == "call-logs":
        query = call_queryset(client, filters)
        if detail:
            call = query.filter(pk=detail).select_related(
                "contact", "branch", *("branch__" + field for field in BRANCH_RELATIONS)
            ).first()
            return {"success": True, "data": call_document(call, client)} if call else ({"success": False, "error": "not_found"}, 404)
        return call_page(request, client, query, filters)
    if endpoint == "unique-numbers-history":
        if "phone_number" not in filters:
            raise ValueError("phone_number is required")
        return call_page(request, client, call_queryset(client, filters), filters)
    if endpoint == "unique-numbers":
        filters = bounded_window(filters, client)
        return number_page(request, client, call_queryset(client, filters, aggregates=True), filters)
    if endpoint in ("call-logs-summary", "analytics-daily"):
        if "date_from" not in filters:
            raise ValueError("A date range is required")
        return summary(call_queryset(client, filters, aggregates=True), filters, daily=endpoint == "analytics-daily")
    raise ValueError("Unknown endpoint")
