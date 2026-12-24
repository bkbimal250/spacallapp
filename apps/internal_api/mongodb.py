"""Lazy PyMongo pool. Importing this module performs no network I/O."""
import os
import threading
import base64
import binascii
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_lock = threading.Lock()
_client = None
_pid = None


def validate_config():
    if not settings.INTERNAL_MONGODB_URI:
        raise ImproperlyConfigured("INTERNAL_MONGODB_URI is required")
    if not settings.INTERNAL_MONGODB_URI.startswith(("mongodb://", "mongodb+srv://")):
        raise ImproperlyConfigured("Invalid MongoDB connection URI")
    if not settings.INTERNAL_API_ENCRYPTION_ENABLED:
        raise ImproperlyConfigured("Internal API response encryption must be enabled")
    if not settings.INTERNAL_API_MASTER_KEY or not settings.INTERNAL_API_CURSOR_SIGNING_KEY:
        raise ImproperlyConfigured("Internal API master and cursor keys are required")
    try:
        if len(base64.urlsafe_b64decode(settings.INTERNAL_API_MASTER_KEY)) != 32:
            raise ValueError
        if len(base64.urlsafe_b64decode(settings.INTERNAL_API_CURSOR_SIGNING_KEY)) < 32:
            raise ValueError
    except (ValueError, TypeError, binascii.Error) as exc:
        raise ImproperlyConfigured("Internal API keys must be URL-safe base64 with at least 32 decoded bytes") from exc
    if not 1 <= settings.INTERNAL_API_DEFAULT_PAGE_SIZE <= settings.INTERNAL_API_MAX_PAGE_SIZE <= 200:
        raise ImproperlyConfigured("Invalid Internal API page limits")
    if not 1 <= settings.INTERNAL_SYNC_BATCH_SIZE <= 10000:
        raise ImproperlyConfigured("Invalid Internal API sync batch size")
    if settings.INTERNAL_SYNC_ENABLED and not re.fullmatch(r"[A-Za-z0-9_-]+", settings.INTERNAL_SYNC_QUEUE):
        raise ImproperlyConfigured("Invalid Internal API sync queue")


def database():
    global _client, _pid
    validate_config()
    with _lock:
        if _client is None or _pid != os.getpid():
            from pymongo import MongoClient
            _client = MongoClient(
                settings.INTERNAL_MONGODB_URI,
                maxPoolSize=settings.INTERNAL_MONGODB_MAX_POOL_SIZE,
                minPoolSize=settings.INTERNAL_MONGODB_MIN_POOL_SIZE,
                connectTimeoutMS=settings.INTERNAL_MONGODB_CONNECT_TIMEOUT_MS,
                serverSelectionTimeoutMS=settings.INTERNAL_MONGODB_SERVER_SELECTION_TIMEOUT_MS,
                socketTimeoutMS=settings.INTERNAL_MONGODB_SOCKET_TIMEOUT_MS,
                tz_aware=True,
            )
            _pid = os.getpid()
        return _client[settings.INTERNAL_MONGODB_DATABASE]


def ping():
    return database().command("ping")
