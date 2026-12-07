from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get


@dataclass(kw_only=True)
class GetDashboard(Get):
    top: int = 5
