from rest_framework import serializers

from tradepilot_apps.common.normalizers import is_valid_domain, normalize_domain

COUNTRY_CODE_PATTERN = r"^[A-Za-z]{2}$"


def checked_domain(value: str | None) -> str | None:
    """Rejects text that is not a domain. The model normalizes (lower case, no scheme or www) when it saves."""
    domain = normalize_domain(value)
    if domain and not is_valid_domain(domain):
        raise serializers.ValidationError("Enter a valid domain such as example.com")
    return value
