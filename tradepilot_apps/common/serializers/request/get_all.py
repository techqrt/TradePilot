from datetime import datetime, time

from django.utils import timezone
from rest_framework import serializers

from tradepilot.config import configurations
from tradepilot.constants import Constants
from tradepilot_apps.common.dataclasses.get_all import GetAll
from tradepilot_apps.common.serializers.request.get import VALUES_PATTERN

DATE_INPUT_FORMAT = "%d-%m-%y"


class GetAllSerializer(serializers.Serializer):
    """A list endpoint with extra filters subclasses this, adds its fields and sets `dataclass_type`
    to a `GetAll` subclass that carries them."""

    dataclass_type = GetAll

    values = serializers.RegexField(
        VALUES_PATTERN, max_length=500, required=False, allow_blank=True, default=""
    )
    page_num = serializers.IntegerField(min_value=1, default=1)
    limit = serializers.IntegerField(
        min_value=1, max_value=configurations.pagination_max_limit, default=configurations.pagination_count
    )
    sort_by = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    sort_order = serializers.ChoiceField(choices=["asc", "desc"], required=False, default="asc")
    filter_key = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    filter_value = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    search_key = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    from_date = serializers.DateField(input_formats=[DATE_INPUT_FORMAT], required=False, default=None)
    to_date = serializers.DateField(input_formats=[DATE_INPUT_FORMAT], required=False, default=None)

    def validate(self, attrs: dict) -> dict:
        sent = getattr(self, "initial_data", {})
        if "company_id" in self.fields and "company_id" in sent and str(sent["company_id"]).strip() == "":
            raise serializers.ValidationError({"company_id": [Constants.blank_company_id]})
        from_date, to_date = attrs.get("from_date"), attrs.get("to_date")
        if from_date and to_date and from_date > to_date:
            raise serializers.ValidationError({"from_date": "from_date must not be after to_date"})
        return attrs

    def create(self, validated_data: dict) -> GetAll:
        validated_data = dict(validated_data)
        if validated_data.get("from_date"):
            validated_data["from_date"] = timezone.make_aware(datetime.combine(validated_data["from_date"], time.min))
        if validated_data.get("to_date"):
            validated_data["to_date"] = timezone.make_aware(datetime.combine(validated_data["to_date"], time.max))
        return self.dataclass_type(**validated_data)


class FilteredGetAllSerializer(GetAllSerializer):
    """A list with extra named filters. Name them in `filter_names`: a blank value (`?module=`) then means the
    filter was not sent, which is what a UI with empty filter boxes produces."""

    filter_names: tuple[str, ...] = ()

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        for name in self.filter_names:
            value = attrs.get(name)
            attrs[name] = None if value in ("", None) else value  # 0 and False are real values, not 'not sent'
        return attrs
