from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel


EDIT_WINDOW = timedelta(minutes=30)
SUBMISSION_COOLDOWN = timedelta(hours=4)
MINIMUM_REQUIRED_SUBMISSIONS = 1
MAXIMUM_SUBMISSIONS = 4
COUNT_FIELDS = (
    "total_calls",
    "cheap_other_calls",
    "genuine_enquiries",
    "whatsapp_enquiries",
    "justdial_enquiries",
    "appointments_calls",
    "clients_visited",
)
FEEDBACK_FIELDS = (*COUNT_FIELDS, "remarks")


class DailyFeedback(BaseModel):
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="daily_feedback"
    )
    manager_name = models.CharField(max_length=255)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    feedback_date = models.DateField(db_index=True)
    submission_sequence = models.PositiveSmallIntegerField(default=1)
    request_key = models.UUIDField(null=True, blank=True, editable=False)
    submitted_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    source = models.CharField(max_length=16, default="android", editable=False)

    total_calls = models.PositiveIntegerField()
    cheap_other_calls = models.PositiveIntegerField()
    genuine_enquiries = models.PositiveIntegerField()
    whatsapp_enquiries = models.PositiveIntegerField()
    justdial_enquiries = models.PositiveIntegerField()
    appointments_calls = models.PositiveIntegerField()
    clients_visited = models.PositiveIntegerField()
    remarks = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-feedback_date", "-submitted_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "feedback_date", "submission_sequence"], name="cmfeedback_unique_day_sequence"
            ),
            models.CheckConstraint(check=models.Q(submission_sequence__gte=1, submission_sequence__lte=4),
                                   name="cmfeedback_sequence_range"),
            models.UniqueConstraint(fields=["branch", "request_key"], name="cmfeedback_unique_request"),
        ]

    @property
    def editable_until(self):
        return self.submitted_at + EDIT_WINDOW


class FeedbackEdit(BaseModel):
    feedback = models.ForeignKey(DailyFeedback, on_delete=models.PROTECT, related_name="edits")
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    editor_name = models.CharField(max_length=255)
    edited_at = models.DateTimeField(auto_now_add=True)
    changes = models.JSONField()

    class Meta:
        ordering = ["-edited_at", "-pk"]
