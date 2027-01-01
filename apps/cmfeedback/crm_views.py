from django.contrib.auth import get_user_model
from datetime import timedelta

from django.db.models import Count, Exists, F, Min, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.branches.models import Branch
from apps.common.utils import get_branch_filter_ids
from core.pagination import StandardResultsSetPagination

from .models import COUNT_FIELDS, DailyFeedback, MINIMUM_REQUIRED_SUBMISSIONS, MAXIMUM_SUBMISSIONS
from .serializers import CRMFeedbackDetailSerializer, CRMFeedbackSerializer


class ReportFilters(serializers.Serializer):
    period = serializers.ChoiceField(choices=["today", "yesterday", "custom", "all"], required=False)
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    country = serializers.CharField(max_length=120, required=False)
    state = serializers.UUIDField(required=False)
    city = serializers.UUIDField(required=False)
    area = serializers.UUIDField(required=False)
    branch = serializers.UUIDField(required=False)
    manager = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=["submitted", "pending"], required=False)

    def validate(self, attrs):
        today = timezone.localdate()
        period = attrs.get("period")
        if period and period != "custom" and ("start_date" in attrs or "end_date" in attrs):
            raise serializers.ValidationError("Date bounds are only supported for a custom period.")
        if period == "custom" and not {"start_date", "end_date"}.issubset(attrs):
            raise serializers.ValidationError("Select both custom dates.")
        if period in ("today", "yesterday"):
            day = today - timedelta(days=1 if period == "yesterday" else 0)
            attrs["start_date"] = attrs["end_date"] = day
        if period == "all":
            return attrs
        attrs["start_date"] = attrs.get("start_date", attrs.get("end_date", today))
        attrs["end_date"] = attrs.get("end_date", today)
        if attrs["start_date"] > attrs["end_date"] or attrs["end_date"] > today:
            raise serializers.ValidationError("Select a valid date range ending today or earlier.")
        return attrs


def scoped_branches(user):
    branch_ids = get_branch_filter_ids(user)
    if branch_ids == ["NONE"]:
        return Branch.all_objects.none()
    branches = Branch.all_objects.all()
    return branches.filter(pk__in=branch_ids) if branch_ids else branches


def filter_branches(branches, filters):
    branches = branches.alias(
        state_key=Coalesce("location_state_id", "location_city__state_id", "location_area__city__state_id"),
        city_key=Coalesce("location_city_id", "location_area__city_id"),
        country_name=Coalesce(
            "location_state__country", "location_city__state__country", "location_area__city__state__country"
        ),
    )
    for field, lookup in (
        ("country", "country_name__iexact"), ("state", "state_key"), ("city", "city_key"),
        ("area", "location_area_id"), ("branch", "pk"),
    ):
        if field in filters:
            branches = branches.filter(**{lookup: filters[field]})
    return branches


class CRMFeedbackView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def list_response(self, request, queryset, serialize, **metadata):
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request)
        response = paginator.get_paginated_response(serialize(page))
        response.data.update(metadata)
        return response

    def filters(self, request):
        serializer = ReportFilters(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        if filters.get("period") == "all":
            branches = scoped_branches(request.user)
            first_date = DailyFeedback.objects.filter(branch__in=branches).aggregate(first=Min("feedback_date"))["first"]
            today = timezone.localdate()
            filters["start_date"] = min(first_date or today, today)
            filters["end_date"] = today
        return filters


class FeedbackRecordsView(CRMFeedbackView):
    def get(self, request):
        filters = self.filters(request)
        records = DailyFeedback.objects.filter(
            branch__in=filter_branches(scoped_branches(request.user), filters),
            feedback_date__range=(filters["start_date"], filters["end_date"]),
        ).select_related("branch")
        if "manager" in filters:
            records = records.filter(manager_id=filters["manager"])
        if filters.get("status") == "pending":
            records = records.none()
        # Counts are daily snapshots. Use only the latest snapshot per branch/day for totals.
        later = DailyFeedback.objects.filter(branch_id=OuterRef("branch_id"),
            feedback_date=OuterRef("feedback_date"), submission_sequence__gt=OuterRef("submission_sequence"))
        totals = records.filter(~Exists(later)).aggregate(**{field: Sum(field, default=0) for field in COUNT_FIELDS})
        day_count = DailyFeedback.objects.filter(branch_id=OuterRef("branch_id"),
            feedback_date=OuterRef("feedback_date")).order_by().values("branch_id").annotate(
                n=Count("pk")).values("n")
        records = records.annotate(daily_submission_count=Subquery(day_count))
        return self.list_response(
            request, records, lambda page: CRMFeedbackSerializer(page, many=True).data,
            totals=totals, totals_basis="latest_branch_day_snapshot", start_date=filters["start_date"], end_date=filters["end_date"],
        )


class FeedbackDetailView(CRMFeedbackView):
    def get(self, request, pk):
        feedback = get_object_or_404(
            DailyFeedback.objects.filter(branch__in=scoped_branches(request.user)).select_related(
                "device", "branch__location_state",
                "branch__location_city__state", "branch__location_area__city__state",
            ).prefetch_related("edits"),
            pk=pk,
        )
        return Response(CRMFeedbackDetailSerializer(feedback).data)


class FeedbackManagersView(CRMFeedbackView):
    def get(self, request):
        branches = scoped_branches(request.user)
        managers = get_user_model().objects.filter(
            Q(pk__in=DailyFeedback.objects.filter(branch__in=branches).values("manager_id"))
            | Q(branch__in=branches, role="spa_manager", is_active=True)
        ).order_by("full_name", "pk").values("id", "full_name")
        return Response(list(managers))


class FeedbackBranchReportView(CRMFeedbackView):
    def get(self, request):
        filters = self.filters(request)
        start, end = filters["start_date"], filters["end_date"]
        days = (end - start).days + 1
        branches = filter_branches(
            scoped_branches(request.user).filter(is_active=True, is_deleted=False), filters
        )
        if "manager" in filters:
            branches = branches.filter(Exists(get_user_model().objects.filter(
                pk=filters["manager"], branch_id=OuterRef("pk"), role="spa_manager", is_active=True
            )))
        submissions = DailyFeedback.objects.filter(
            branch_id=OuterRef("pk"), feedback_date__range=(start, end)
        ).order_by().values("branch_id").annotate(total=Count("feedback_date", distinct=True)).values("total")
        total_submissions = DailyFeedback.objects.filter(
            branch_id=OuterRef("pk"), feedback_date__range=(start, end)
        ).order_by().values("branch_id").annotate(total=Count("pk")).values("total")
        branches = branches.annotate(
            submitted_days=Coalesce(Subquery(submissions), 0),
            submission_count=Coalesce(Subquery(total_submissions), 0),
            pending_days=days - F("submitted_days"),
        ).order_by("spa_name", "pk")
        if filters.get("status") == "submitted":
            branches = branches.filter(submitted_days__gt=0)
        elif filters.get("status") == "pending":
            branches = branches.filter(pending_days__gt=0)
        counts = branches.aggregate(submitted=Sum("submitted_days", default=0), branches=Count("pk"))
        totals = {"submitted_days": counts["submitted"], "pending_days": counts["branches"] * days - counts["submitted"]}
        histogram = dict.fromkeys(range(MAXIMUM_SUBMISSIONS + 1), 0)
        groups = DailyFeedback.objects.filter(branch__in=branches, feedback_date__range=(start, end)).order_by().values(
            "branch_id", "feedback_date").annotate(n=Count("pk"))
        for group in groups.iterator():
            histogram[group["n"]] += 1
        histogram[0] = totals["pending_days"]
        return self.list_response(
            request, branches.values("id", "spa_name", "submitted_days", "pending_days", "submission_count"), list,
            totals=totals, submission_distribution=histogram,
            minimum_required_submissions=MINIMUM_REQUIRED_SUBMISSIONS,
            start_date=start, end_date=end,
        )
