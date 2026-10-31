from tradepilot_apps.common.serializers.response import EnvelopeSerializer, PageSerializer
from tradepilot_apps.companies.serializers.response.get.contact import ContactSerializer


class ContactPageSerializer(PageSerializer):
    data = ContactSerializer(many=True)


class ContactListResponseSerializer(EnvelopeSerializer):
    data = ContactPageSerializer()
