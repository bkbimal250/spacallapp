from celery import shared_task
from django.conf import settings
from django.utils import timezone


def _heartbeat(task_name, *, processed=0, error_code="", success=False, lag=None):
    from .models import SyncHeartbeat
    heartbeat, _ = SyncHeartbeat.objects.get_or_create(pk=1)
    heartbeat.task_name = task_name
    heartbeat.last_seen_at = timezone.now()
    if success:
        heartbeat.last_success_at = heartbeat.last_seen_at
    heartbeat.last_error_code = error_code[:80]
    heartbeat.last_processed_count = processed
    heartbeat.last_lag_seconds = lag
    heartbeat.save(update_fields=["task_name", "last_seen_at", "last_success_at", "last_error_code", "last_processed_count", "last_lag_seconds"])


@shared_task(bind=True, name="apps.internal_api.tasks.incremental_sync", autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=300, retry_jitter=True, retry_kwargs={"max_retries": 5})
def incremental_sync(self):
    if not settings.INTERNAL_SYNC_ENABLED:
        return 0
    from .services.worker_control import sync_lock
    with sync_lock() as acquired:
        return _replay_batch() if acquired else None


def _replay_batch():
    from .models import SyncControl
    if not SyncControl.objects.filter(pk=1, enabled=True, paused=False).exists():
        return None
    from .services.synchronization import process_events
    from .mongodb import database
    try:
        db = database()
        snapshot = db.sync_state.find_one(
            {"_id": "call_logs", "phase": "complete", "snapshot_complete_at": {"$type": "date"}},
            {"_id": 1}, max_time_ms=3000,
        )
        if not snapshot:
            return None
        processed = process_events()
        from .models import ChangeEvent
        oldest = ChangeEvent.objects.filter(processed_at__isnull=True).order_by("created_at").values_list("created_at", flat=True).first()
        lag = max(0, int((timezone.now() - oldest).total_seconds())) if oldest else 0
        failed = ChangeEvent.objects.filter(processed_at__isnull=True, attempt_count__gt=0).exists()
        _heartbeat("incremental_sync", processed=processed, error_code="event_retry_pending" if failed else "", success=not failed, lag=lag)
        try:
            observed_at = timezone.now()
            state = {"worker_last_seen_at": observed_at, "worker_last_processed_count": processed, "worker_last_lag_seconds": lag, "worker_last_error_code": "event_retry_pending" if failed else ""}
            if not failed:
                state["worker_last_success_at"] = observed_at
            db.sync_state.update_one({"_id": "journal"}, {"$set": state}, upsert=True)
        except Exception:
            # PostgreSQL heartbeat remains authoritative for the admin dashboard;
            # the Mongo copy is a best-effort signal for company read readiness.
            pass
        return processed
    except Exception as exc:
        _heartbeat("incremental_sync", error_code=type(exc).__name__)
        raise


@shared_task(bind=True, name="apps.internal_api.tasks.reconcile", autoretry_for=(Exception,), retry_backoff=True, retry_backoff_max=300, retry_jitter=True, retry_kwargs={"max_retries": 5})
def reconcile(self):
    if not settings.INTERNAL_SYNC_ENABLED:
        return None
    from .services.synchronization import reconcile_batch
    from .services.worker_control import sync_lock
    with sync_lock() as acquired:
        return reconcile_batch() if acquired else None


@shared_task(name="apps.internal_api.tasks.cleanup_audit")
def cleanup_audit():
    if not settings.INTERNAL_API_ENABLED:
        return 0
    from datetime import timedelta
    from django.utils import timezone
    from .models import APIAudit
    cutoff = timezone.now() - timedelta(days=settings.INTERNAL_API_AUDIT_RETENTION_DAYS)
    deleted, _ = APIAudit.objects.filter(created_at__lt=cutoff).delete()
    return deleted


@shared_task(name="apps.internal_api.tasks.cleanup_journal")
def cleanup_journal():
    """Bounded retention of acknowledged events; pending changes are retained."""
    if not settings.INTERNAL_SYNC_ENABLED:
        return 0
    from datetime import timedelta
    from django.utils import timezone
    from .models import ChangeEvent
    cutoff = timezone.now() - timedelta(days=getattr(settings, "INTERNAL_SYNC_JOURNAL_RETENTION_DAYS", 30))
    ids = list(ChangeEvent.objects.filter(processed_at__lt=cutoff).order_by("id").values_list("id", flat=True)[:1000])
    deleted, _ = ChangeEvent.objects.filter(id__in=ids, processed_at__lt=cutoff).delete()
    return deleted
