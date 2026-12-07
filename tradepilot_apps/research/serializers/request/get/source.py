from tradepilot_apps.common.serializers.fields import StrictChoiceField
from tradepilot_apps.common.serializers.request.get_all import GetAllSerializer
from tradepilot_apps.research.dataclasses.request.get.source import GetAllSources
from tradepilot_apps.research.services.sources import STATES


class GetAllSourcesSerializer(GetAllSerializer):
    dataclass_type = GetAllSources

    state = StrictChoiceField(choices=STATES, required=False, allow_blank=True, default=None)

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        attrs["state"] = attrs.get("state") or None
        return attrs
