from tradepilot_apps.common.models import ComplianceStatus, SourceType
from tradepilot_apps.companies.models import (
    Company, CompanyAlias, CompanyLegalEntity, CompanyRelationship, LegalEntity, LegalEntityRelationship, LinkType,
)
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.evidence.tests.factories import make_claim, make_definition, make_source

ROUTE = "companies-company-identity-get"
KEYS = {"companyId", "companyName", "entityKind", "primaryDomain", "countryCode", "identityConfidence", "identityResolvedAt",
        "mergedInto", "legalEntity", "candidateCount", "parents", "subsidiaries", "names", "links", "mergedFrom",
        "possibleDuplicates", "possibleDuplicateCount"}


class CompanyIdentityTests(CompaniesApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.company = self.make_company("Acme Widgets", primary_domain="acme.example", country_code="US")

    def identity(self, company: Company | None = None) -> dict:
        response = self.get(ROUTE, company_id=(company or self.company).pk)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["data"]

    def entity(self, name: str, link_type: str | None = None) -> LegalEntity:
        entity = LegalEntity.objects.create(legal_name=name, jurisdiction="US")
        if link_type:
            CompanyLegalEntity.objects.create(company=self.company, legal_entity=entity, link_type=link_type)
        return entity

    def restricted_claim(self):
        field = make_definition("identity.legal_name")
        source = make_source(SourceType.REGISTRY_GLEIF, url="https://x.example/r", compliance_status=ComplianceStatus.RESTRICTED)
        return make_claim(self.company, field, "v", source=source, source_type=SourceType.REGISTRY_GLEIF)

    def test_a_company_with_nothing_recorded_has_empty_blocks(self) -> None:
        data = self.identity()
        self.assertEqual(set(data), KEYS)
        self.assertEqual((data["companyName"], data["primaryDomain"], data["countryCode"], data["identityConfidence"]),
                         ("Acme Widgets", "acme.example", "US", None))
        self.assertEqual((data["mergedInto"], data["legalEntity"], data["candidateCount"], data["possibleDuplicateCount"]),
                         (None, None, 0, 0))
        for key in ("parents", "subsidiaries", "names", "links", "mergedFrom", "possibleDuplicates"):
            self.assertEqual(data[key], [], key)

    def test_parents_and_subsidiaries_come_only_from_the_confirmed_entity(self) -> None:
        candidate = self.entity("Maybe Acme", LinkType.CANDIDATE)
        rejected = self.entity("Not Acme", LinkType.REJECTED)
        stranger = self.entity("Someone Elses Parent")
        for child in (candidate, rejected):
            LegalEntityRelationship.objects.create(child=child, parent=stranger, relationship_type="DIRECT_PARENT")
        data = self.identity()
        self.assertEqual((data["legalEntity"], data["parents"], data["candidateCount"]), (None, [], 1))

        mine = self.entity("Acme Widgets Inc", LinkType.PRIMARY)
        parent, child = self.entity("Acme Group"), self.entity("Acme Asia")
        LegalEntityRelationship.objects.create(child=mine, parent=parent, relationship_type="DIRECT_PARENT")
        LegalEntityRelationship.objects.create(child=child, parent=mine, relationship_type="ULTIMATE_PARENT")
        data = self.identity()
        self.assertEqual((data["legalEntity"]["legalEntityId"], data["legalEntity"]["legalName"]), (mine.pk, "Acme Widgets Inc"))
        self.assertEqual([(r["legalName"], r["relationshipType"]) for r in data["parents"]], [("Acme Group", "DIRECT_PARENT")])
        self.assertEqual([(r["legalName"], r["relationshipType"]) for r in data["subsidiaries"]], [("Acme Asia", "ULTIMATE_PARENT")])

    def test_names_and_corporate_links_both_ways_without_other_relationships_or_restricted_rows(self) -> None:
        CompanyAlias.objects.create(company=self.company, alias_type="BRAND", value="Widgetry")
        hidden = CompanyAlias.objects.create(company=self.company, alias_type="BRAND", value="Hidden")
        hidden.evidence_claims.add(self.restricted_claim())
        owner = self.make_company("Owner Group")
        out = CompanyRelationship.objects.create(company=self.company, related_name="Widgetry Brand Co", relationship_type="BRAND_OF")
        incoming = CompanyRelationship.objects.create(company=owner, related_company=self.company, relationship_type="PARENT_OF")
        CompanyRelationship.objects.create(company=self.company, related_name="A Supplier", relationship_type="SUPPLIER_OF")
        data = self.identity()
        self.assertEqual([(r["aliasType"], r["value"]) for r in data["names"]], [("BRAND", "Widgetry")])
        links = {r["relationshipId"]: r for r in data["links"]}
        self.assertEqual(set(links), {out.pk, incoming.pk})
        self.assertEqual((links[out.pk]["direction"], links[out.pk]["otherCompanyId"], links[out.pk]["otherName"]),
                         ("OUTGOING", None, "Widgetry Brand Co"))
        self.assertEqual((links[incoming.pk]["direction"], links[incoming.pk]["otherCompanyId"], links[incoming.pk]["otherName"]),
                         ("INCOMING", owner.pk, "Owner Group"))

    def test_possible_duplicates_are_the_same_website_or_the_same_name_in_the_same_country(self) -> None:
        website = self.make_company("Completely Different", primary_domain="acme.example", country_code="DE")
        name = self.make_company("acme widgets", country_code="US")
        self.make_company("Acme Widgets", country_code="GB")                     # same name, other country
        self.make_company("Acme Widgets")                                        # same name, country unknown
        self.make_company("Unrelated", primary_domain="other.example", country_code="US")
        gone = self.make_company("Acme Widgets", country_code="US")
        Company.remove(gone.pk)
        data = self.identity()
        self.assertEqual([(r["companyId"], r["reason"]) for r in data["possibleDuplicates"]],
                         [(website.pk, "SAME_WEBSITE"), (name.pk, "SAME_NAME_AND_COUNTRY")])
        self.assertEqual(data["possibleDuplicateCount"], 2)

    def test_a_company_without_a_website_is_not_a_duplicate_of_every_other_one_without(self) -> None:
        bare = self.make_company("Bare One", country_code="US")
        self.make_company("Bare Two", country_code="US")
        self.assertEqual(self.identity(bare)["possibleDuplicates"], [])

    def test_the_list_is_cut_to_ten_and_the_count_is_the_whole(self) -> None:
        for _ in range(12):
            self.make_company("Copy", primary_domain="acme.example")
        data = self.identity()
        self.assertEqual((len(data["possibleDuplicates"]), data["possibleDuplicateCount"]), (10, 12))

    def test_a_merged_company_points_at_the_one_that_replaced_it(self) -> None:
        old = self.make_company("Acme Widgets", primary_domain="acme.example", country_code="US")
        CompanyAlias.objects.create(company=old, alias_type="BRAND", value="Old brand")
        Company.mark_merged(old.pk, self.company.pk)
        Company.remove(self.make_company("Just deleted").pk)                      # deleted, but never merged into anything
        data = self.identity(old)
        self.assertEqual(data["mergedInto"], {"companyId": self.company.pk, "companyName": "Acme Widgets"})
        self.assertEqual((data["names"], data["possibleDuplicates"], data["links"]), ([], [], []))
        survivor = self.identity()
        self.assertEqual(survivor["mergedFrom"], [{"companyId": old.pk, "companyName": "Acme Widgets"}])
        self.assertEqual((survivor["mergedInto"], survivor["possibleDuplicates"]), (None, []))

    def test_a_deleted_or_missing_company_is_a_404(self) -> None:
        gone = self.make_company("Gone")
        Company.remove(gone.pk)
        for company_id in (gone.pk, 999999):
            self.assertEqual(self.get(ROUTE, company_id=company_id).status_code, 404)

    def test_it_needs_a_signed_in_user_and_a_company_id_and_only_reads(self) -> None:
        self.assertEqual(self.get(ROUTE).status_code, 400)
        self.assertEqual(self.get(ROUTE, company_id="x").status_code, 400)
        self.assertEqual(self.post(ROUTE, {"company_id": self.company.pk}).status_code, 405)
        self.sign_out()
        self.assertEqual(self.get(ROUTE, company_id=self.company.pk).status_code, 401)
