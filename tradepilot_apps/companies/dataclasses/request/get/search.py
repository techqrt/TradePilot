from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get


@dataclass(kw_only=True)
class GetSearch(Get):
    search_key: str
    limit: int = 5
