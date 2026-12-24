from contextlib import contextmanager

from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder

from ..models import SyncControl


SYNC_LOCK_ID = 1543472909
CONTROL_ACTIONS = ("enable_capture", "disable_capture", "pause", "resume")


class SyncControlError(Exception):
    pass


@contextmanager
def sync_lock():
    """Serialize replay, reconciliation and snapshot work across PostgreSQL sessions."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [SYNC_LOCK_ID])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [SYNC_LOCK_ID])


@transaction.atomic
def change_control(action):
    if action not in CONTROL_ACTIONS:
        raise ValueError("Invalid synchronization action")
    if action in ("enable_capture", "resume") and not settings.INTERNAL_SYNC_ENABLED:
        raise SyncControlError("INTERNAL_SYNC_ENABLED is false")
    if action in ("enable_capture", "resume") and not MigrationRecorder(connection).migration_qs.filter(
        app="internal_api", name="0007_journal_trigger_defaults"
    ).exists():
        raise SyncControlError("Apply Internal API migration 0007 before enabling capture or resuming replay")
    control = SyncControl.objects.select_for_update().filter(pk=1).first()
    if control is None:
        if action == "resume":
            raise SyncControlError("Enable journal capture before resuming replay")
        control, _ = SyncControl.objects.select_for_update().get_or_create(
            pk=1, defaults={"enabled": False, "paused": True}
        )
    if action == "resume" and not control.enabled:
        raise SyncControlError("Enable journal capture before resuming replay")
    desired = {
        "enable_capture": (True, control.paused if control.enabled else True),
        "disable_capture": (False, True),
        "pause": (control.enabled, True),
        "resume": (control.enabled, False),
    }[action]
    if desired != (control.enabled, control.paused):
        control.enabled, control.paused = desired
        control.save(update_fields=["enabled", "paused", "updated_at"])
    return control
