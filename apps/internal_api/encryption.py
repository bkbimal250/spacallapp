import base64
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings


def _master_key():
    try:
        key = base64.urlsafe_b64decode(settings.INTERNAL_API_MASTER_KEY)
    except Exception as exc:
        raise ValueError("Invalid internal API master key") from exc
    if len(key) != 32:
        raise ValueError("Internal API master key must be 32 bytes, URL-safe base64 encoded")
    return key


def wrap_key(raw_key):
    nonce = os.urandom(12)
    return base64.urlsafe_b64encode(nonce + AESGCM(_master_key()).encrypt(nonce, raw_key, b"internal-api-client-key-v1")).decode()


def unwrap_key(wrapped):
    value = base64.urlsafe_b64decode(wrapped)
    return AESGCM(_master_key()).decrypt(value[:12], value[12:], b"internal-api-client-key-v1")


def encrypt_response(client, payload, *, request_id, status):
    if not settings.INTERNAL_API_ENCRYPTION_ENABLED:
        raise ValueError("Internal API response encryption is required")
    nonce = os.urandom(12)
    aad = f"1:{client.client_id}:{client.key_id}:{request_id}:{status}".encode()
    plaintext = json.dumps(payload, separators=(",", ":"), default=str).encode()
    combined = AESGCM(unwrap_key(client.encrypted_key)).encrypt(nonce, plaintext, aad)
    b64 = lambda value: base64.b64encode(value).decode()
    return {
        "version": "1", "encrypted": True, "algorithm": "AES-256-GCM",
        "key_id": client.key_id, "request_id": str(request_id),
        "nonce": b64(nonce), "ciphertext": b64(combined[:-16]), "tag": b64(combined[-16:]),
    }
