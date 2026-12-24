import base64
import binascii
import hashlib
import ipaddress
import json
import secrets
import uuid

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.contrib.auth.hashers import check_password, make_password
from django.core import signing
from django.core.cache import cache
from django.utils import timezone

from .encryption import wrap_key
from .models import APIClient


def issue_secret(client):
    value = secrets.token_urlsafe(48)
    client.secret_hash = make_password(value)
    client.policy_version += 1
    client.save(update_fields=["secret_hash", "policy_version", "updated_at"])
    return value


def issue_encryption_key(client):
    value = secrets.token_bytes(32)
    client.encrypted_key = wrap_key(value)
    client.key_id = "client-key-" + secrets.token_hex(6)
    client.policy_version += 1
    client.save(update_fields=["encrypted_key", "key_id", "policy_version", "updated_at"])
    import base64
    return base64.b64encode(value).decode()


def authenticate(request):
    client_id = request.headers.get("X-Client-ID", "")
    secret = request.headers.get("X-API-Secret", "")
    if not client_id or not secret or len(client_id) > 40 or len(secret) > 256:
        return None
    client = APIClient.objects.filter(client_id=client_id).first()
    if not client or not check_password(secret, client.secret_hash):
        return None
    if not client.active or client.revoked_at or client.expires_at and client.expires_at <= timezone.now():
        return None
    try:
        remote = ipaddress.ip_address(request.META["REMOTE_ADDR"])
        if client.ip_allowlist and not any(remote in ipaddress.ip_network(net, strict=False) for net in client.ip_allowlist):
            return None
    except (KeyError, ValueError):
        return None
    return client


def check_rate(client):
    # cache.add/incr is atomic with the production Redis cache.
    bucket = timezone.now().strftime("%Y%m%d%H%M")
    key = f"internal-api-rate:{client.pk}:{bucket}"
    if cache.add(key, 1, timeout=120):
        return True
    return cache.incr(key) <= client.rate_limit_per_minute


def cursor_digest(client, filters):
    source = json.dumps({"client": client.client_id, "policy": client.policy_version, "filters": filters}, sort_keys=True)
    return hashlib.sha256(source.encode()).hexdigest()


def _cursor_key():
    key = settings.INTERNAL_API_CURSOR_SIGNING_KEY
    try:
        if len(base64.b64decode(key, altchars=b"-_", validate=True)) >= 32:
            return key
    except (ValueError, TypeError, binascii.Error):
        pass
    raise ImproperlyConfigured("Internal API cursor signing key must contain at least 32 encoded bytes")


def encode_cursor(client, filters, values):
    return signing.dumps({"binding": cursor_digest(client, filters), "values": values}, key=_cursor_key(), salt="internal-api-cursor")


def decode_cursor(client, filters, token):
    try:
        data = signing.loads(token, key=_cursor_key(), fallback_keys=(), salt="internal-api-cursor", max_age=86400)
    except signing.BadSignature as exc:
        raise ValueError("Invalid cursor") from exc
    if data.get("binding") != cursor_digest(client, filters):
        raise ValueError("Cursor does not match this request")
    return data["values"]
