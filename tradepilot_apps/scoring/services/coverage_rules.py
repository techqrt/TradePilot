"""The scoring rules, in one place so the business can read and change them (a change is reviewed like any code change).

**What a dimension value means (owner decision 2026-11-24): evidence-weighted coverage.** A dimension lists the profile
fields that inform it. Its value is how many of those fields have a value, each counted by how well it is backed:
a VERIFIED value counts fully, an unverified one less. So the value measures *how completely and reliably we know the
company on that topic*, not how good a commercial fit it is. Fit rules would need the business to define them.

The status points and the input lists below are the agent's proposal and are placeholders until the owner approves them."""

from tradepilot_apps.common.models import ScoreDimension, VerificationStatus

# How much one filled field counts, by how well it is backed. Proposal, not decided.
STATUS_POINTS = {
    VerificationStatus.VERIFIED: 1.0,
    VerificationStatus.USER_PROVIDED: 0.8,
    VerificationStatus.INFERRED: 0.5,
    VerificationStatus.UNVERIFIED: 0.3,
    VerificationStatus.CONFLICTING: 0.3,
}

# Dictionary field keys that inform each dimension. DATA_EVIDENCE_CONFIDENCE and EXISTING_RELATIONSHIP_STRENGTH are
# worked out differently (see the engine) and are not listed here.
INPUTS: dict[str, list[str]] = {
    ScoreDimension.COMPANY_FIT: [
        "company.business_type", "company.business_model", "company.estimated_company_size",
        "company.estimated_annual_revenue", "company.country", "company.city",
    ],
    ScoreDimension.PRODUCT_FIT: [
        "product.product_categories", "product.primary_product_category", "product.secondary_product_categories",
        "opportunity.products_we_can_supply", "opportunity.product_customer_fit",
    ],
    ScoreDimension.MARKET_FIT: [
        "geo.countries_served", "brand.target_customer_segment", "brand.product_positioning", "competition.main_competitor_brands",
    ],
    ScoreDimension.SOURCING_FIT: [
        "sourcing.sourcing_countries", "sourcing.current_supplier_type", "sourcing.certifications_compliance_requirements",
        "sourcing.supplier_switching_signal", "trade.recent_sourcing_signals",
    ],
    ScoreDimension.PRICE_FIT: [
        "brand.price_positioning", "opportunity.estimated_order_size", "opportunity.expected_moq",
        "opportunity.likely_annual_purchase_potential", "opportunity.recommended_price_position",
    ],
    ScoreDimension.CHANNEL_FIT: [
        "channels.distribution_model", "channels.retail_store_presence", "channels.e_commerce_presence",
        "channels.marketplaces", "channels.key_retail_customers", "channels.major_sales_channels",
    ],
    ScoreDimension.SUSTAINABILITY_FIT: ["brand.sustainability_positioning", "sourcing.certifications_compliance_requirements"],
    ScoreDimension.GROWTH_TRIGGER: [
        "events.recent_product_launches", "events.recent_expansion", "events.recent_trade_fairs",
        "events.buying_trigger", "events.evidence_of_buying_trigger",
    ],
    ScoreDimension.DECISION_MAKER_ACCESS: [
        "people.executive_decision_maker", "people.buying_sourcing_decision_maker", "people.decision_maker_public_email",
        "people.decision_maker_public_phone", "people.other_relevant_decision_makers", "people.public_staff_contacts",
    ],
}

# Existing relationship strength comes from what people did (the engagement summary), never from evidence claims.
# These are keys of `EngagementSummary` values; a value that is empty or false does not count.
ENGAGEMENT_INPUTS = [
    "firstOutreachDate", "lastContactDate", "responseStatus", "responseSentiment", "meetingStatus",
    "requirementReceived", "sampleRequested", "sampleSent", "quotationSent", "quotationValue",
]
# What a person reads in a score explanation for each engagement fact.
ENGAGEMENT_LABELS = {
    "firstOutreachDate": "first outreach date", "lastContactDate": "last contact date", "responseStatus": "response status",
    "responseSentiment": "response sentiment", "meetingStatus": "meeting status", "requirementReceived": "requirement received",
    "sampleRequested": "sample requested", "sampleSent": "sample sent", "quotationSent": "quotation sent",
    "quotationValue": "quotation value",
}
ENGAGEMENT_POINTS = 1.0
