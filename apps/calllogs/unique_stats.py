"""Device-scoped unique call statistics. Historical rows are never rewritten."""
from datetime import timedelta

from django.db.models import CharField, Count, Q, Value
from django.db.models.functions import Coalesce, Left, Length, Substr, Trim
from django.db.models import Case, When, F
from django.db.models.functions import Concat
from django.db.models import Func
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .filters import CallLogFilter
from .models import CallLog


class UniqueStatsParams(serializers.Serializer):
    quick_date = serializers.ChoiceField(choices=("today", "yesterday", "custom"), required=False)
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    sim_number = serializers.CharField(required=False, max_length=20, allow_blank=False)

    def validate(self, attrs):
        start, end = attrs.get("start_date"), attrs.get("end_date")
        if bool(start) != bool(end) or (start and end and start > end):
            raise serializers.ValidationError("Provide a valid inclusive start and end date.")
        if attrs.get("quick_date") == "custom" and not start:
            raise serializers.ValidationError("Custom dates are required.")
        if start and attrs.get("quick_date") not in (None, "custom"):
            raise serializers.ValidationError("Choose a preset or a custom range.")
        return attrs


def normalized_calls(queryset):
    # PostgreSQL removes formatting without truncating country codes.
    # Bare Indian mobile numbers and 91-prefixed Indian mobiles share +91.
    # Other unqualified numbers retain their own namespace.
    cleaned = Func(Trim(F("phone_number")), Value(r"[^0-9]"), Value(""), Value("g"),
                   function="regexp_replace", output_field=CharField())
    queryset = queryset.annotate(_digits=cleaned).annotate(_length=Length("_digits"))
    valid = Q(phone_number__regex=r"^[[:space:]]*[+]?[0-9][0-9[:space:]().-]*[[:space:]]*$")
    valid &= Q(_length__gte=7, _length__lte=17)
    valid &= ~Q(_digits__regex=r"^0+$")
    queryset = queryset.filter(valid)
    return queryset.annotate(_number=Case(
        When(phone_number__regex=r"^[[:space:]]*[+]", then=Concat(Value("+"), F("_digits"))),
        When(_digits__startswith="00", then=Concat(Value("+"), Substr("_digits", 3))),
        When(_digits__regex=r"^91[6-9][0-9]{9}$", then=Concat(Value("+"), F("_digits"))),
        When(_digits__regex=r"^[6-9][0-9]{9}$", then=Concat(Value("+91"), F("_digits"))),
        default=Concat(Value("national:"), F("_digits")),
        output_field=CharField(),
    )).filter(_number__regex=r"^([+][1-9][0-9]{6,14}|national:[0-9]{7,15})$")


class UniqueCallStatsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Share the existing verified session / signed-device resolution.
        from apps.dashboard.views import _authenticated_dashboard_device
        user = request.user
        if getattr(user, "role", None) != "spa_manager" and not hasattr(user, "device_id"):
            raise PermissionDenied("Registered Android device required.")
        device, diagnostics = _authenticated_dashboard_device(request)
        if (not device or not device.branch_id or diagnostics["resolution_source"] == "LEGACY_DEVICE"
                or not device.is_registered or not device.is_active or device.is_blocked
                or (getattr(user, "role", None) == "spa_manager"
                    and device.branch_id != user.branch_id)):
            raise PermissionDenied("Authorized registered device required.")
        supplied = request.query_params.get("device")
        if supplied and supplied != device.device_id:
            raise PermissionDenied("Device does not match the authenticated device.")
        if "branch" in request.query_params or "device_id" in request.query_params:
            raise serializers.ValidationError("Branch and device overrides are not accepted.")
        params = UniqueStatsParams(data=request.query_params)
        params.is_valid(raise_exception=True)
        data = params.validated_data
        filters = {}
        if "start_date" in data:
            filters.update(start_date=data["start_date"], end_date=data["end_date"])
        else:
            day = timezone.localdate()
            if data.get("quick_date", "today") == "yesterday":
                day -= timedelta(days=1)
            filters.update(start_date=day, end_date=day)
        if "sim_number" in data:
            filters["sim_number"] = data["sim_number"]
        scoped = CallLog.objects.filter(device_id=device.pk, branch_id=device.branch_id)
        filtered = CallLogFilter(filters, queryset=scoped)
        if not filtered.is_valid():
            raise serializers.ValidationError(filtered.errors)
        qs = normalized_calls(filtered.qs)
        categories = ("incoming", "outgoing", "missed", "rejected")
        return Response(qs.aggregate(
            **{category: Count("_number", distinct=True, filter=Q(call_type=category))
               for category in categories},
            total_unique=Count("_number", distinct=True, filter=Q(call_type__in=categories)),
        ))
