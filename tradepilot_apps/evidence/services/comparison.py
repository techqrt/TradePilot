import json
from typing import Any


def comparison_key(value: Any) -> str:
    """Two values with the same key count as the same answer: case, spacing, list order and 5 versus 5.0 are ignored."""
    return json.dumps(_normalize(value), sort_keys=True, ensure_ascii=False)


def _normalize(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return sorted((_normalize(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    return value
