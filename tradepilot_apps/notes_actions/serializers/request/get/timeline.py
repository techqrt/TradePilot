from datetime import datetime, time

from django.utils import timezone
from rest_framework import serializers

from tradepilot.config import configurations
from tradepilot.constants import Constants
from tradepilot_apps.common.serializers.fields import OptionalIntegerField, StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import DATE_INPUT_FORMAT
from tradepilot_apps.notes_actions.dataclasses.request.get.timeline import GetTimeline
from tradepilot_apps.notes_actions.services.timeline import KINDS


class GetTimelineSerializer(serializers.Serializer):
    """The history of one company or one contact (at least one of the two ids). Newest first unless `sort_order=asc`.
    `from_date` / `to_date` (DD-MM-YY, both days included) bound when things happened."""

    company_id = OptionalIntegerField(min_value=1)
    contact_id = OptionalIntegerField(min_value=1)
    kind = StrictChoiceField(choices=[(kind, kind) for kind in KINDS], required=False, allow_blank=True, default=None)
    from_date = serializers.DateField(input_formats=[DATE_INPUT_FORMAT], required=False, default=None)
    to_date = serializers.DateField(input_formats=[DATE_INPUT_FORMAT], required=False, default=None)
    sort_order = serializers.ChoiceField(choices=["asc", "desc"], required=False, default="desc")
    page_num = serializers.IntegerField(min_value=1, default=1)
    limit = serializers.IntegerField(min_value=1, max_value=configurations.pagination_max_limit, default=configurations.pagination_count)

    def validate(self, attrs: dict) -> dict:
        if attrs.get("company_id") is None and attrs.get("contact_id") is None:
            raise serializers.ValidationError({"company_id": [Constants.timeline_needs_scope]})
        if attrs["from_date"] and attrs["to_date"] and attrs["from_date"] > attrs["to_date"]:
            raise serializers.ValidationError({"from_date": "from_date must not be after to_date"})
        attrs["kind"] = attrs.get("kind") or None
        return attrs

    def create(self, validated_data: dict) -> GetTimeline:
        data = dict(validated_data)
        if data["from_date"]:
            data["from_date"] = timezone.make_aware(datetime.combine(data["from_date"], time.min))
        if data["to_date"]:
            data["to_date"] = timezone.make_aware(datetime.combine(data["to_date"], time.max))
        return GetTimeline(**data)
