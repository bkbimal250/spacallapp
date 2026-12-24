import secrets
import uuid

from django.db import models
from django.utils import timezone


def new_client_id():
    return "mc_" + secrets.token_urlsafe(18)


class APIClient(models.Model):
    """Company API credentials and access policy."""

    client_id = models.CharField(max_length=40, unique=True, default=new_client_id)
    name = models.CharField(max_length=160)
    secret_hash = models.CharField(max_length=255)
    encrypted_key = models.TextField()
    key_id = models.CharField(max_length=64, default="client-key-v1")
    active = models.BooleanField(default=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.CharField(max_length=40, blank=True, default="")
    revocation_reason = models.CharField(max_length=240, blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    permissions = models.JSONField(default=list)
    all_branches = models.BooleanField(default=False)
    branch_ids = models.JSONField(default=list)
    phone_access = models.CharField(max_length=8, choices=[("masked", "Masked"), ("full", "Full")], default="masked")
    ip_allowlist = models.JSONField(default=list)
    rate_limit_per_minute = models.PositiveIntegerField(default=60)
    max_page_size = models.PositiveIntegerField(default=50)
    max_date_range_days = models.PositiveIntegerField(default=31)
    policy_version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name


class APIAudit(models.Model):
    client = models.ForeignKey(APIClient, on_delete=models.SET_NULL, null=True)
    request_id = models.UUIDField(unique=True)
    endpoint = models.CharField(max_length=120)
    status = models.PositiveSmallIntegerField()
    duration_ms = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        indexes = [models.Index(fields=["client", "created_at"])]


class APISecurityAudit(models.Model):
    actor_id = models.CharField(max_length=40)
    client = models.ForeignKey(APIClient, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=40)
    metadata = models.JSONField(default=dict, blank=True)
    request_id = models.UUIDField(default=uuid.uuid4, unique=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
