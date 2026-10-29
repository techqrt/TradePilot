from dataclasses import dataclass, field


@dataclass
class Refresh:
    refresh: str = field(repr=False)
