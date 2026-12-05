from dataclasses import dataclass


@dataclass(kw_only=True)
class DecideLegalEntity:
    company_id: int
    legal_entity_id: int
    note: str = ""
    user_id: int | None = None
    present_url: str | None = None


@dataclass(kw_only=True)
class LookupLegalEntity:
    company_id: int
    user_id: int | None = None
    present_url: str | None = None
