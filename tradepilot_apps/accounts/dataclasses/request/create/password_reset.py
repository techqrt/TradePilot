from dataclasses import dataclass, field


@dataclass
class ForgotPassword:
    email: str = field(repr=False)


@dataclass
class ResetPasswordWithLink:
    uid: str = field(repr=False)
    token: str = field(repr=False)
    new_password: str = field(repr=False)
