
from importlib import import_module

from django.db import migrations


def retire_capture(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '2s'")
    legacy = import_module("apps.internal_api.migrations.0003_synccontrol_changeevent")
    legacy.remove_triggers(apps, schema_editor)
    apps.get_model("internal_api", "SyncControl").objects.using(schema_editor.connection.alias).filter(
        pk=1, enabled=True,
    ).update(enabled=False, paused=True)


def restore_triggers(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '2s'")
    legacy = import_module("apps.internal_api.migrations.0003_synccontrol_changeevent")
    legacy.install_triggers(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("internal_api", "0007_journal_trigger_defaults")]
    operations = [
        migrations.RunPython(retire_capture, restore_triggers),
        # Keep the legacy tables and their contents for review or rollback.
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.DeleteModel("ChangeEvent"),
            migrations.DeleteModel("SyncHeartbeat"),
            migrations.DeleteModel("SyncControl"),
        ]),
    ]
