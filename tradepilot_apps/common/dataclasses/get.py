from dataclasses import dataclass


@dataclass
class Get:
    values: str = ""
    present_url: str | None = None
    user_id: int | None = None

    @property
    def values_list(self) -> list[str]:
        return [value for value in self.values.split(",") if value]
