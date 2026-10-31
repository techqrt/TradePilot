from dataclasses import dataclass


@dataclass
class CreateContact:
    company_id: int
    full_name: str
    job_title: str | None = None
    seniority: str | None = None
    department: str | None = None
    buying_role: str | None = None
    influence_level: str | None = None
    email: str | None = None
    phone: str | None = None
    linkedin_url: str | None = None
    preferred_channel: str | None = None
    do_not_contact: bool | None = None
    external_ref: str | None = None
    user_id: int | None = None

    @property
    def optional_fields(self) -> dict:
        """Only what the client sent; a null on create means the same as leaving it out."""
        names = ("job_title", "seniority", "department", "buying_role", "influence_level", "email", "phone",
                 "linkedin_url", "preferred_channel", "do_not_contact", "external_ref")
        return {name: getattr(self, name) for name in names if getattr(self, name) is not None}
