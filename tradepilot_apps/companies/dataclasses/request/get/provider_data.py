from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get import Get


@dataclass(kw_only=True)
class GetProviderData(Get):
    company_id: int
