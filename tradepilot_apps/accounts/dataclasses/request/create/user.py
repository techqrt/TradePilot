from dataclasses import dataclass, field


@dataclass
class CreateUser:
    email: str
    name: str
    role: str
    password: str = field(repr=False)
