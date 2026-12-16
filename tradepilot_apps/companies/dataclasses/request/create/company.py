from dataclasses import dataclass


@dataclass
class CreateCompany:
    display_name: str
    entity_kind: str | None = None
    primary_domain: str | None = None
    country_code: str | None = None
    owner_id: int | None = None
    external_ref: str | None = None
    brand_name: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    notes_type: str | None = None
    notes_text: str | None = None
    research_objective: str | None = None
    criteria_id: int | None = None
    user_id: int | None = None

    @property
    def optional_fields(self) -> dict:
        """Only what the client sent; a null on create means the same as leaving it out."""
        sent = {"entity_kind": self.entity_kind, "primary_domain": self.primary_domain,
                "country_code": self.country_code, "owner_id": self.owner_id, "external_ref": self.external_ref}
        return {name: value for name, value in sent.items() if value is not None}

    @property
    def inputs(self) -> dict:
        """The optional details to keep as given; empty when the client sent none."""
        sent = {"brand_name": self.brand_name, "contact_name": self.contact_name, "contact_email": self.contact_email,
                "contact_phone": self.contact_phone, "notes_type": self.notes_type, "notes_text": self.notes_text,
                "research_objective": self.research_objective, "criteria_id": self.criteria_id}
        return {name: value for name, value in sent.items() if value}
