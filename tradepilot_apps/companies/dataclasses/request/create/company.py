from dataclasses import dataclass


@dataclass
class CreateCompany:
    display_name: str
    entity_kind: str | None = None
    primary_domain: str | None = None
    country_code: str | None = None
    owner_id: int | None = None
    external_ref: str | None = None
    user_id: int | None = None

    @property
    def optional_fields(self) -> dict:
        """Only what the client sent; a null on create means the same as leaving it out."""
        sent = {"entity_kind": self.entity_kind, "primary_domain": self.primary_domain,
                "country_code": self.country_code, "owner_id": self.owner_id, "external_ref": self.external_ref}
        return {name: value for name, value in sent.items() if value is not None}
