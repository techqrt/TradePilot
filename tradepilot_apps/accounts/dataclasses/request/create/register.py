from dataclasses import dataclass, field


@dataclass
class Register:
    email: str
    name: str
    role: str
    password: str = field(repr=False)
