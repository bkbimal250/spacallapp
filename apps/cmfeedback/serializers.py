from rest_framework import serializers

from .models import COUNT_FIELDS, DailyFeedback, FEEDBACK_FIELDS, FeedbackEdit


class FeedbackInputSerializer(serializers.ModelSerializer):
    class Meta:
        model = DailyFeedback
        fields = FEEDBACK_FIELDS
        extra_kwargs = {
            **{field: {"min_value": 0, "max_value": 2_147_483_647} for field in COUNT_FIELDS},
            "remarks": {"max_length": 2000},
        }

    def to_internal_value(self, data):
        unexpected = set(data) - set(FEEDBACK_FIELDS) if isinstance(data, dict) else set()
        if unexpected:
            raise serializers.ValidationError({key: "This field cannot be submitted." for key in sorted(unexpected)})
        return super().to_internal_value(data)


class AndroidFeedbackSerializer(serializers.ModelSerializer):
    editable_until = serializers.DateTimeField(read_only=True)

    class Meta:
        model = DailyFeedback
        fields = ("id", "feedback_date", "submitted_at", "updated_at", "editable_until", *FEEDBACK_FIELDS)


class FeedbackEditSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeedbackEdit
        fields = ("id", "editor_name", "edited_at", "changes")


class CRMFeedbackSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.spa_name")

    class Meta:
        model = DailyFeedback
        fields = (
            "id", "feedback_date", "submitted_at", "updated_at", "source",
            "branch", "branch_name", "manager", "manager_name", *FEEDBACK_FIELDS,
        )


class CRMFeedbackDetailSerializer(CRMFeedbackSerializer):
    edits = FeedbackEditSerializer(many=True)
    device_name = serializers.CharField(source="device.phone_name")
    location = serializers.SerializerMethodField()

    class Meta(CRMFeedbackSerializer.Meta):
        fields = (*CRMFeedbackSerializer.Meta.fields, "edits", "device_name", "location")

    def get_location(self, feedback):
        branch = feedback.branch
        area = branch.location_area
        city = branch.location_city or (area.city if area else None)
        state = branch.location_state or (city.state if city else None)
        return {
            "country": state.country if state else "",
            "state": state.name if state else branch.state,
            "city": city.name if city else branch.city,
            "area": area.name if area else branch.area,
        }
