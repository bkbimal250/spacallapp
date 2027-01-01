from django.db import migrations, models
from django.db.models import Count


def validate_existing(apps, schema_editor):
    feedback = apps.get_model("cmfeedback", "DailyFeedback")
    rows = feedback.objects.using(schema_editor.connection.alias)
    if rows.filter(branch_id__isnull=True).exists() or rows.filter(feedback_date__isnull=True).exists():
        raise RuntimeError("Feedback has missing branch or date; review before migration.")
    if rows.values("branch_id", "feedback_date").annotate(n=Count("pk")).filter(n__gt=1).exists():
        raise RuntimeError("Duplicate branch/day feedback requires review before migration.")


class Migration(migrations.Migration):
    dependencies = [("cmfeedback", "0001_initial")]

    operations = [
        migrations.RunPython(validate_existing, migrations.RunPython.noop),
        migrations.AddField(model_name="dailyfeedback", name="submission_sequence",
                            field=models.PositiveSmallIntegerField(default=1)),
        migrations.AddField(model_name="dailyfeedback", name="request_key",
                            field=models.UUIDField(blank=True, editable=False, null=True)),
        migrations.RemoveConstraint(model_name="dailyfeedback", name="cmfeedback_unique_branch_day"),
        migrations.AddConstraint(model_name="dailyfeedback", constraint=models.UniqueConstraint(
            fields=("branch", "feedback_date", "submission_sequence"), name="cmfeedback_unique_day_sequence")),
        migrations.AddConstraint(model_name="dailyfeedback", constraint=models.CheckConstraint(
            check=models.Q(submission_sequence__gte=1, submission_sequence__lte=4), name="cmfeedback_sequence_range")),
        migrations.AddConstraint(model_name="dailyfeedback", constraint=models.UniqueConstraint(
            fields=("branch", "request_key"), name="cmfeedback_unique_request")),
    ]
