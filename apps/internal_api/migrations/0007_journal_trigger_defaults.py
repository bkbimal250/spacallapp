from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("internal_api", "0006_security_audit_metadata")]
    operations = [
        # The capture trigger inserts rows directly, outside Django's ORM.
        migrations.RunSQL(
            """
            ALTER TABLE internal_api_changeevent
                ALTER COLUMN attempt_count SET DEFAULT 0,
                ALTER COLUMN last_error_code SET DEFAULT '';
            """,
            """
            ALTER TABLE internal_api_changeevent
                ALTER COLUMN attempt_count DROP DEFAULT,
                ALTER COLUMN last_error_code DROP DEFAULT;
            """,
        ),
    ]
