from datetime import datetime, time, timedelta
from math import ceil
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from core.authentication import DeviceAuthentication, SessionAwareJWTAuthentication
from apps.branches.models import Branch

from .models import (DailyFeedback, EDIT_WINDOW, FEEDBACK_FIELDS, FeedbackEdit,
                     MAXIMUM_SUBMISSIONS, MINIMUM_REQUIRED_SUBMISSIONS, SUBMISSION_COOLDOWN)
from .serializers import AndroidFeedbackSerializer, AndroidFeedbackSummarySerializer, FeedbackInputSerializer

BUSINESS_TZ = ZoneInfo("Asia/Kolkata")


def feedback_status(branch_id, user_id, now):
    day = now.astimezone(BUSINESS_TZ).date()
    rows = list(DailyFeedback.objects.filter(branch_id=branch_id, feedback_date=day)
                .order_by("submission_sequence"))
    count = len(rows)
    last = rows[-1].submitted_at if rows else None
    midnight = datetime.combine(day + timedelta(days=1), time.min, BUSINESS_TZ)
    next_at = min(last + SUBMISSION_COOLDOWN, midnight) if last and count < MAXIMUM_SUBMISSIONS else midnight
    can_submit = count < MAXIMUM_SUBMISSIONS and (not last or now >= last + SUBMISSION_COOLDOWN)
    remaining = 0 if can_submit else max(0, ceil((next_at - now).total_seconds()))
    return {
        "feedback_date": day, "submitted_count": count, "maximum_submissions": MAXIMUM_SUBMISSIONS,
        "minimum_required_submissions": MINIMUM_REQUIRED_SUBMISSIONS,
        "remaining_submissions": max(0, MAXIMUM_SUBMISSIONS - count),
        "daily_requirement_completed": count >= MINIMUM_REQUIRED_SUBMISSIONS,
        "can_submit": can_submit, "can_submit_today": can_submit,
        "last_submitted_at": last, "next_allowed_at": (last + SUBMISSION_COOLDOWN if last else None) if can_submit else next_at,
        "cooldown_remaining_seconds": remaining, "server_time": now,
        "submission_sequence": count + 1 if count < MAXIMUM_SUBMISSIONS else None,
        "today_submissions": AndroidFeedbackSummarySerializer(rows, many=True, context={"user_id": user_id}).data,
    }


class AndroidFeedbackView(APIView):
    authentication_classes = [SessionAwareJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.user.role != "spa_manager" or not request.user.branch_id:
            raise PermissionDenied("Daily feedback requires a SPA manager assigned to a branch.")
        self.device, _ = DeviceAuthentication().authenticate(request)
        branch = self.device.branch
        if not branch or branch.pk != request.user.branch_id or not branch.is_active or branch.is_deleted:
            raise PermissionDenied("This registered phone must be mapped to your active branch.")

    def get(self, request):
        now = timezone.now()
        branch_feedback = DailyFeedback.objects.filter(branch_id=self.device.branch_id)
        recent = branch_feedback.filter(manager=request.user, submitted_at__gt=now - EDIT_WINDOW)
        acknowledged_key = None
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except (ValueError, TypeError, AttributeError):
            key = None
        if key and branch_feedback.filter(manager=request.user, request_key=key).exists():
            acknowledged_key = str(key)
        return Response({
            **feedback_status(self.device.branch_id, request.user.pk, now),
            "acknowledged_request_key": acknowledged_key,
            "results": AndroidFeedbackSerializer(recent, many=True, context={"user_id": request.user.pk}).data,
        })

    @transaction.atomic
    def post(self, request):
        serializer = FeedbackInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key = request.headers.get("Idempotency-Key")
        if key:
            try:
                key = UUID(key)
            except (ValueError, TypeError, AttributeError):
                return Response({"code": "invalid_request_key", "detail": "Invalid submission request key."}, status=400)
        # Lock the branch even when no feedback exists. All managers/devices share this lock.
        Branch.all_objects.select_for_update().get(pk=self.device.branch_id)
        now = timezone.now()
        if key:
            existing = DailyFeedback.objects.filter(branch_id=self.device.branch_id, request_key=key).first()
            if existing:
                if existing.manager_id != request.user.pk or any(
                    getattr(existing, field) != serializer.validated_data.get(field, "") for field in FEEDBACK_FIELDS
                ):
                    return Response({"code": "request_key_conflict", "detail": "Submission key already used."}, status=409)
                return Response(AndroidFeedbackSerializer(existing, context={"user_id": request.user.pk}).data)
        state = feedback_status(self.device.branch_id, request.user.pk, now)
        if not state["can_submit"]:
            limit = state["submitted_count"] >= MAXIMUM_SUBMISSIONS
            return Response({
                "code": "daily_limit" if limit else "cooldown",
                "detail": "Daily submission limit reached." if limit else "Wait four hours between submissions.",
                "next_allowed_at": state["next_allowed_at"], "server_time": now,
            }, status=status.HTTP_409_CONFLICT)
        feedback = DailyFeedback.objects.create(
            **serializer.validated_data, branch_id=self.device.branch_id, feedback_date=state["feedback_date"],
            submission_sequence=state["submission_sequence"], request_key=key, manager=request.user,
            manager_name=request.user.full_name, device=self.device, submitted_at=now,
        )
        return Response(AndroidFeedbackSerializer(feedback, context={"user_id": request.user.pk}).data,
                        status=status.HTTP_201_CREATED)


class AndroidFeedbackEditView(AndroidFeedbackView):
    http_method_names = ["patch", "options"]

    @transaction.atomic
    def patch(self, request, pk):
        feedback = get_object_or_404(
            DailyFeedback.objects.select_for_update(),
            pk=pk, manager=request.user, branch_id=self.device.branch_id,
        )
        if timezone.now() >= feedback.editable_until:
            return Response({"code": "edit_expired", "detail": "The 30-minute edit window has ended."}, status=403)

        serializer = FeedbackInputSerializer(feedback, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = {
            key: {"before": getattr(feedback, key), "after": value}
            for key, value in serializer.validated_data.items()
            if getattr(feedback, key) != value
        }
        if changes:
            for field, change in changes.items():
                setattr(feedback, field, change["after"])
            feedback.save(update_fields=[*changes, "updated_at"])
            FeedbackEdit.objects.create(
                feedback=feedback, editor=request.user, editor_name=request.user.full_name, changes=changes
            )
        return Response(AndroidFeedbackSerializer(feedback, context={"user_id": request.user.pk}).data)
