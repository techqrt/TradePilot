from dataclasses import dataclass

from tradepilot_apps.common.dataclasses.get_all import GetAll


@dataclass(kw_only=True)
class GetAllUsers(GetAll):
    role: str | None = None

    @property
    def named_filters(self) -> dict:
        return {"role": self.role}
