from dataclasses import dataclass


@dataclass(frozen=True)
class PublicCompanyFacts:
    """The only facts about a company that may be sent to an outside model: what is already public. Nothing else
    leaves the system: no notes, actions, contacts (names, emails, phones), sales-owned fields, owner or user data."""

    name: str
    aliases: tuple[str, ...]
    domain: str | None
    country_code: str | None

    def as_subject(self) -> str:
        """The company as it is named inside a question: `Name (domain)`, with other names after it. Public facts only."""
        details = [self.domain] if self.domain else []
        if self.aliases:
            details.append("also known as " + "; ".join(self.aliases))
        return f"{self.name} ({', '.join(details)})" if details else self.name

    def as_prompt_block(self) -> str:
        lines = [f"Company name: {self.name}"]
        if self.aliases:
            lines.append("Also known as: " + "; ".join(self.aliases))
        if self.domain:
            lines.append(f"Website domain: {self.domain}")
        if self.country_code:
            lines.append(f"Country (ISO code): {self.country_code}")
        return "\n".join(lines)


def public_facts(company) -> PublicCompanyFacts:
    """Builds the facts from named columns only, so a column added to `Company` later is never sent by accident."""
    aliases = tuple(company.aliases.order_by("normalized_value").values_list("value", flat=True))
    return PublicCompanyFacts(
        name=company.display_name, aliases=aliases, domain=company.primary_domain, country_code=company.country_code
    )
