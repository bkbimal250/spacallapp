import re
from datetime import datetime, timedelta, timezone
from uuid import UUID


ID_FIELDS = ("country_id", "state_id", "city_id", "area_id", "branch_id")
CALL_TYPES = {"incoming", "outgoing", "missed", "rejected"}
DATE_FIELDS = {"date_filter", "date_from", "date_to"}
LOCATION_FIELDS = set(ID_FIELDS)

ENDPOINT_PARAMS = {
    "countries": set(),
    "states": {"country_id"},
    "cities": {"state_id"},
    "areas": {"city_id"},
    "branches": LOCATION_FIELDS,
    "call-logs": LOCATION_FIELDS | {"call_type", "phone_number"} | DATE_FIELDS | {"page_size", "cursor"},
    "call-logs-summary": LOCATION_FIELDS | {"call_type", "phone_number"} | DATE_FIELDS,
    "unique-numbers": LOCATION_FIELDS | {"call_type", "phone_number"} | DATE_FIELDS | {"page_size", "cursor"},
    "unique-numbers-history": LOCATION_FIELDS | {"call_type", "phone_number"} | DATE_FIELDS | {"page_size", "cursor"},
    "analytics-daily": LOCATION_FIELDS | {"call_type", "phone_number"} | DATE_FIELDS,
    "search": LOCATION_FIELDS | {"call_type", "search", "category", "cursor", "page_size"} | DATE_FIELDS,
    "health": set(),
}


class FilterPermissionDenied(PermissionError):
    """A supported filter is outside the client's granted data policy."""


def parse_filters(params, client, endpoint=None):
    supported = ENDPOINT_PARAMS.get(endpoint)
    if supported is not None:
        unsupported = sorted(set(params.keys()) - supported)
        if unsupported:
            raise ValueError(f"Unsupported parameter for {endpoint}: {unsupported[0]}")
    result = {}
    for field in ID_FIELDS:
        values = params.getlist(field)
        if values:
            parts = [piece.strip() for item in values for piece in item.split(",")]
            if len(parts) > 50 or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", piece) for piece in parts):
                raise ValueError(f"Invalid {field}")
            if field != "country_id":
                try:
                    parts = [str(UUID(piece)) for piece in parts]
                except ValueError as exc:
                    raise ValueError(f"Invalid {field}") from exc
            result[field] = list(dict.fromkeys(parts))
    call_type = params.get("call_type")
    if call_type:
        if call_type not in CALL_TYPES:
            raise ValueError("Invalid call_type")
        result["call_type"] = call_type
    phone = params.get("phone_number")
    if phone:
        if client.phone_access != "full":
            raise FilterPermissionDenied("Phone lookup requires full phone access")
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
            raise ValueError("phone_number must use international format, for example +919876543210")
        result["phone_number"] = phone
    search = params.get("search")
    if search:
        search = search.strip()
        if not re.fullmatch(r"[\w +.-]{2,80}", search):
            raise ValueError("Invalid search")
        result["search"] = search
    preset = (params.get("date_filter") or "").lower()
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    weekday = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    previous_month = (month - timedelta(days=1)).replace(day=1)
    ranges = {
        "today": (today, today + timedelta(days=1)),
        "yesterday": (today - timedelta(days=1), today),
        "last_7_days": (today - timedelta(days=6), today + timedelta(days=1)),
        "last_30_days": (today - timedelta(days=29), today + timedelta(days=1)),
        "this_week": (weekday, weekday + timedelta(days=7)),
        "last_week": (weekday - timedelta(days=7), weekday),
        "this_month": (month, (month + timedelta(days=31)).replace(day=1)),
        "last_month": (previous_month, month),
    }
    if preset and preset not in ranges and preset != "custom":
        raise ValueError("Invalid date_filter")
    if preset == "custom" or params.get("date_from") or params.get("date_to"):
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", params["date_from"]) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", params["date_to"]):
                raise ValueError("Invalid date")
            start = datetime.fromisoformat(params["date_from"]).replace(tzinfo=timezone.utc)
            end = datetime.fromisoformat(params["date_to"]).replace(tzinfo=timezone.utc) + timedelta(days=1)
        except (KeyError, ValueError, OverflowError) as exc:
            raise ValueError("Use date_from/date_to as YYYY-MM-DD") from exc
    elif preset:
        start, end = ranges[preset]
    else:
        start = end = None
    if start:
        if end <= start or (end - start).days > min(366, client.max_date_range_days):
            raise ValueError("Date range exceeds client limit")
        result["date_from"] = start.isoformat()
        result["date_to"] = end.isoformat()
    return result


def country_id(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def normalize_phone(number, country):
    if not number or not re.fullmatch(r"\+?[0-9 ()-]+", number):
        return None
    digits = re.sub(r"[^0-9]", "", number)
    if number.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if country == "India" and len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    return None
