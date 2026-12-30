from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from core.authentication import DeviceAuthentication, SessionAwareJWTAuthentication

from .models import DailyFeedback, EDIT_WINDOW, FeedbackEdit
from .serializers import AndroidFeedbackSerializer, FeedbackInputSerializer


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
        return Response({
            "server_time": now.isoformat(),
            "can_submit_today": not branch_feedback.filter(feedback_date=timezone.localdate(now)).exists(),
            "results": AndroidFeedbackSerializer(recent, many=True).data,
        })

    def post(self, request):
        serializer = FeedbackInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        now = timezone.now()
        feedback, created = DailyFeedback.objects.get_or_create(
            branch_id=self.device.branch_id,
            feedback_date=timezone.localdate(now),
            defaults={
                **serializer.validated_data,
                "manager": request.user,
                "manager_name": request.user.full_name,
                "device": self.device,
                "submitted_at": now,
            },
        )
        if not created:
            return Response(
                {"detail": "Daily feedback has already been submitted for this branch."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(AndroidFeedbackSerializer(feedback).data, status=status.HTTP_201_CREATED)


class AndroidFeedbackEditView(AndroidFeedbackView):
    http_method_names = ["patch", "options"]

    @transaction.atomic
    def patch(self, request, pk):
        feedback = get_object_or_404(
            DailyFeedback.objects.select_for_update(),
            pk=pk, manager=request.user, branch_id=self.device.branch_id,
        )
        if timezone.now() >= feedback.editable_until:
            raise PermissionDenied("The 30-minute edit window has ended.")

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
        return Response(AndroidFeedbackSerializer(feedback).data)
