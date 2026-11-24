# Dictionary approval review (S-1 to S-4)

Status: **owner answers recorded 2026-11-24; nothing is approved yet** (an ADMIN approves in the admin site).

**Owner answers:** approve this set now and add the rest later as new rows; `required_confidence` empty; `min_source_categories` 1 everywhere and 3 for `company.business_model`; module mapping, ownership and typed rows accepted as drafted.

Status detail: All 146 rows are `DRAFT`. This sheet lists what the owner must confirm. Generated from `tradepilot_apps/dictionary/data/field_dictionary_draft.csv`, which stays the source and is edited by hand.

## How to answer

Answer each module table (OK, or write the change in the last column). When every module is answered, an ADMIN approves the rows in the admin site (action: Approve selected). The agent never approves.

## Counts

- Rows: 146. Modules used: 14 of 15. Modules with no row: PRODUCT_ASSORTMENT_DEEP.
- Owner type: RESEARCH 99, DERIVED 36, SALES 10, SYSTEM 1.
- Cardinality: ONE 128, MANY 18.

## Decisions needed

1. **S-1 Module mapping**: confirm the module of every row below (the 15 modules come from the handover).
2. **S-1 Field count**: the UI has 144 fields (146 rows here with the added ones); scope says 180 to 200. Approve this set now and add the rest later as new rows, or wait for the full list? A change after approval is a new DRAFT version, so approving now is safe.
3. **S-2 Ownership**: confirm `SALES` (manual only, AI never writes), `DERIVED` (computed, nobody types it) and `SYSTEM`. A wrong mark changes who may write the field.
4. **S-3 `required_confidence`**: only identity at 95 is defined. Proposal: empty everywhere else. `is_required_for_stop` false everywhere unless you name the stop fields.
5. **S-4 `min_source_categories`**: only business model is defined (3 where available). Proposal: 1 for every other field. `VERIFIED` is refused below the minimum.
6. Rows whose notes start with 'typed' live in company columns, not profile values, and stay for UI parity. Confirm.

## Finding

The draft CSV has no `required_confidence`, `min_source_categories` or `is_required_for_stop` columns, so `load_field_dictionary` leaves them at their defaults (empty, 1, false). The business-model rule (3 source categories) exists only as a note on `company.business_model`. **Done after the answers:** the CSV has a `min_source_categories` column (1, business model 3) and the loader reads it (blank = leave stored value alone); `required_confidence` and `is_required_for_stop` stay empty/false.

## Proposed values (agent proposal, not decided)

| Setting | Proposal |
|---|---|
| `required_confidence` | empty (identity is gated by the 95 company threshold, not per field) |
| `min_source_categories` | 1, business model 3 |
| `is_required_for_stop` | false |

## Rows by module

### INTERNAL_RELATIONSHIP (31)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `internal.client_id` | Client ID | TEXT | ONE | SYSTEM | false | typed: Company.company_id / external_ref; internal identifier, not researched | |
| `internal.first_outreach_date` | First Outreach Date | DATETIME | ONE | DERIVED | false | derived: earliest DONE Action.completed_at with a channel | |
| `internal.last_contact_date` | Last Contact Date | DATETIME | ONE | DERIVED | false | derived: latest DONE Action.completed_at | |
| `internal.last_contact_channel` | Last Contact Channel | ENUM | ONE | DERIVED | false | derived from latest DONE Action.channel | |
| `internal.outreach_attempts` | Outreach Attempts | NUMBER | ONE | DERIVED | false | derived: count of DONE actions with a channel | |
| `internal.email_status` | Email Status | TEXT | ONE | DERIVED | false | derived: latest Action.outcome on channel EMAIL | |
| `internal.linkedin_status` | LinkedIn Status | TEXT | ONE | DERIVED | false | derived: latest Action.outcome on channel LINKEDIN | |
| `internal.whatsapp_status` | WhatsApp Status | TEXT | ONE | DERIVED | false | derived: latest Action.outcome on channel WHATSAPP | |
| `internal.response_status` | Response Status | TEXT | ONE | DERIVED | false | derived: latest DONE Action.outcome | |
| `internal.response_sentiment` | Response Sentiment | ENUM | ONE | DERIVED | false | derived from latest DONE Action.response_sentiment | |
| `internal.meeting_status` | Meeting Status | TEXT | ONE | DERIVED | false | derived: latest MEETING Action status/outcome | |
| `internal.meeting_date` | Meeting Date | DATETIME | ONE | DERIVED | false | derived: latest MEETING Action due_at / completed_at | |
| `internal.requirement_received` | Requirement Received | LONG_TEXT | ONE | DERIVED | false | derived: latest REQUIREMENT Note | |
| `internal.sample_requested` | Sample Requested | BOOLEAN | ONE | DERIVED | false | derived: any Action outcome REQUESTED_SAMPLE | |
| `internal.sample_sent` | Sample Sent | BOOLEAN | ONE | DERIVED | false | derived: any DONE SEND_SAMPLE Action | |
| `internal.sample_feedback` | Sample Feedback | LONG_TEXT | ONE | DERIVED | false | derived: latest SAMPLE_FEEDBACK Note | |
| `internal.quotation_sent` | Quotation Sent | BOOLEAN | ONE | DERIVED | false | derived: any DONE SEND_QUOTATION Action | |
| `internal.quotation_value` | Quotation Value | DECIMAL | ONE | DERIVED | false | derived: latest DONE SEND_QUOTATION quotation_value + currency | |
| `internal.negotiation_status` | Negotiation Status | TEXT | ONE | SALES | true | manual only; flag: value list not defined | |
| `internal.objection` | Objection | LONG_TEXT | ONE | DERIVED | false | derived: latest OBJECTION Note | |
| `internal.next_follow_up_date` | Next Follow-Up Date | DATETIME | ONE | DERIVED | false | derived: earliest open Action due_at | |
| `internal.next_action` | Next Action | TEXT | ONE | DERIVED | false | derived: earliest open Action title | |
| `internal.sales_owner` | Sales Owner | TEXT | ONE | SALES | true | typed: Company.owner (FK to User); no ProfileField row; sign-off S-9 | |
| `internal.opportunity_stage` | Opportunity Stage | TEXT | ONE | SALES | true | manual only; flag: stage list not defined (UI shows demo pills only) | |
| `internal.opportunity_value` | Opportunity Value | DECIMAL | ONE | SALES | true | manual only; currency to be recorded with the value | |
| `internal.opportunity_probability` | Opportunity Probability | NUMBER | ONE | SALES | true | manual only; 0 to 100 | |
| `internal.expected_order_date` | Expected Order Date | DATE | ONE | SALES | true | manual only | |
| `internal.po_status` | PO Status | TEXT | ONE | SALES | true | manual only; flag: value list not defined | |
| `internal.first_order_value` | First Order Value | DECIMAL | ONE | SALES | true | manual only | |
| `internal.repeat_order_potential` | Repeat Order Potential | TEXT | ONE | SALES | true | manual only | |
| `internal.customer_status` | Customer Status | TEXT | ONE | SALES | true | manual only; flag: value list not defined | |

### IDENTITY_ENTITY_RESOLUTION (2)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `identity.company_name` | Company Name | TEXT | ONE | RESEARCH | true | typed: Company.display_name; row kept for UI parity | |
| `identity.website_domain` | Website Domain | URL | ONE | RESEARCH | true | typed: Company.primary_domain (normalized: lowercase, no scheme or path) | |

### PEOPLE_DECISION_MAKERS (26)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `people.contact_person` | Contact Person | TEXT | ONE | RESEARCH | true | typed: Contact.full_name; see sign-off S-6 (Contact table vs dictionary rows) | |
| `people.phone_1` | Phone 1 | PHONE | ONE | RESEARCH | true | personal-data rules apply; sign-off S-7: collapse Phone 1-3 into one MANY field? | |
| `people.phone_2` | Phone 2 | PHONE | ONE | RESEARCH | true | see Phone 1 | |
| `people.phone_3` | Phone 3 | PHONE | ONE | RESEARCH | true | see Phone 1 | |
| `people.email_1` | Email 1 | EMAIL | ONE | RESEARCH | true | personal-data rules apply; sign-off S-7: collapse Email 1-3 into one MANY field? | |
| `people.email_2` | Email 2 | EMAIL | ONE | RESEARCH | true | see Email 1 | |
| `people.email_3` | Email 3 | EMAIL | ONE | RESEARCH | true | see Email 1 | |
| `people.executive_decision_maker` | Executive Decision Maker | TEXT | ONE | RESEARCH | true | backed by Contact (department EXECUTIVE); see sign-off S-6 | |
| `people.executive_role` | Executive Role | TEXT | ONE | RESEARCH | true | backed by Contact.job_title; see sign-off S-6 | |
| `people.executive_linkedin` | Executive LinkedIn | URL | ONE | RESEARCH | true | backed by Contact.linkedin_url; see sign-off S-6 | |
| `people.buying_sourcing_decision_maker` | Buying / Sourcing Decision Maker | TEXT | ONE | RESEARCH | true | backed by Contact (departments PROCUREMENT, SOURCING); see sign-off S-6 | |
| `people.buying_sourcing_role` | Buying / Sourcing Role | TEXT | ONE | RESEARCH | true | backed by Contact.job_title; see sign-off S-6 | |
| `people.decision_maker_public_email` | Decision Maker Public Email | EMAIL | ONE | RESEARCH | true | backed by Contact.email; public sources only; see sign-off S-6 | |
| `people.decision_maker_public_phone` | Decision Maker Public Phone | PHONE | ONE | RESEARCH | true | backed by Contact.phone; public sources only; see sign-off S-6 | |
| `people.economic_buyer` | Economic Buyer | TEXT | ONE | RESEARCH | true | backed by Contact.buying_role ECONOMIC_BUYER; see sign-off S-6 | |
| `people.procurement_buyer` | Procurement Buyer | TEXT | ONE | RESEARCH | true | backed by Contact.buying_role PROCUREMENT_BUYER; see sign-off S-6 | |
| `people.category_buyer` | Category Buyer | TEXT | ONE | RESEARCH | true | backed by Contact.buying_role CATEGORY_BUYER; see sign-off S-6 | |
| `people.technical_quality_influencer` | Technical / Quality Influencer | TEXT | ONE | RESEARCH | true | backed by Contact.buying_role TECHNICAL_INFLUENCER; see sign-off S-6 | |
| `people.final_approver` | Final Approver | TEXT | ONE | RESEARCH | true | backed by Contact.buying_role FINAL_APPROVER; see sign-off S-6 | |
| `people.decision_maker_seniority` | Decision-Maker Seniority | ENUM | ONE | RESEARCH | true | backed by Contact.seniority; see sign-off S-6 | |
| `people.decision_maker_influence` | Decision-Maker Influence | ENUM | ONE | RESEARCH | true | backed by Contact.influence_level; see sign-off S-6 | |
| `people.procurement_team_size` | Procurement Team Size | NUMBER | ONE | RESEARCH | true |  | |
| `people.other_relevant_decision_makers` | Other Relevant Decision Makers | LIST | MANY | RESEARCH | true | backed by Contact rows; see sign-off S-6 | |
| `people.decision_maker_verification` | Decision-Maker Verification | ENUM | ONE | DERIVED | false | derived from the contact's claims; flag: overlaps VerificationStatus, may be redundant | |
| `people.preferred_contact_channel` | Preferred Contact Channel | ENUM | ONE | RESEARCH | true | backed by Contact.preferred_channel | |
| `people.public_staff_contacts` | Public Staff Contacts | LIST | MANY | RESEARCH | true | personal data; people named in a staff or sales-rep list on the company's own site; one claim per person as 'Name, Title / email / phone'; no erase command yet (owner decision 2026-11-24) | |

### COMPANY_PROFILE (9)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `company.status` | Status | TEXT | ONE | RESEARCH | true | flag: label ambiguous (company operating status vs account status); needs business definition | |
| `company.corporate_office_address` | Corporate Office Address | LONG_TEXT | ONE | RESEARCH | true |  | |
| `company.business_type` | Business Type | TEXT | ONE | RESEARCH | true | flag: value list not defined in sources | |
| `company.business_model` | Business Model | TEXT | ONE | RESEARCH | true | proposal: min_source_categories 3 where available (handover); not a conclusion from a listing alone | |
| `company.city` | City | TEXT | ONE | RESEARCH | true |  | |
| `company.state_province` | State / Province | TEXT | ONE | RESEARCH | true |  | |
| `company.country` | Country | COUNTRY | ONE | RESEARCH | true | typed: Company.country_code (ISO 3166-1 alpha-2) | |
| `company.estimated_company_size` | Estimated Company Size | TEXT | ONE | RESEARCH | true | estimate; range text until a banding is agreed | |
| `company.estimated_annual_revenue` | Estimated Annual Revenue | TEXT | ONE | RESEARCH | true | estimate; range text with currency until a banding is agreed | |

### SALES_CHANNELS_DISTRIBUTION (7)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `channels.distribution_model` | Distribution Model | TEXT | ONE | RESEARCH | true | flag: value list not defined in sources | |
| `channels.retail_store_presence` | Retail / Store Presence | TEXT | ONE | RESEARCH | true | rule: physical-store claims need evidence_scope PHYSICAL_STORE; an online listing never proves it | |
| `channels.e_commerce_presence` | E-commerce Presence | TEXT | ONE | RESEARCH | true | flag: value list not defined in sources | |
| `channels.marketplaces` | Marketplaces | LIST | MANY | RESEARCH | true |  | |
| `channels.key_retail_customers` | Key Retail Customers | LIST | MANY | RESEARCH | true | also CompanyRelationship RETAIL_PARTNER; never concluded from a listing alone | |
| `channels.number_of_stores` | Number of Stores | NUMBER | ONE | RESEARCH | true | rule: physical-store claims need evidence_scope PHYSICAL_STORE | |
| `channels.major_sales_channels` | Major Sales Channels | LIST | MANY | RESEARCH | true |  | |

### DIGITAL_PRESENCE (3)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `digital.company_linkedin_page` | Company LinkedIn Page | URL | ONE | RESEARCH | true |  | |
| `digital.existing_prospect_linkedin` | Existing Prospect LinkedIn | URL | ONE | RESEARCH | true | flag: label ambiguous (company page vs person); needs business definition | |
| `digital.online_store_url` | Online Store URL | URL | ONE | RESEARCH | true |  | |

### PRODUCT_CATEGORY_INTELLIGENCE (4)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `product.product_categories` | Product Categories | LIST | MANY | RESEARCH | true |  | |
| `product.primary_product_category` | Primary Product Category | TEXT | ONE | RESEARCH | true |  | |
| `product.secondary_product_categories` | Secondary Product Categories | LIST | MANY | RESEARCH | true |  | |
| `product.seasonality` | Seasonality | TEXT | ONE | RESEARCH | true |  | |

### GEOGRAPHIC_MARKET_FOOTPRINT (1)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `geo.countries_served` | Countries Served | LIST | MANY | RESEARCH | true | list of ISO 3166-1 alpha-2 codes | |

### SOURCING_PROCUREMENT (4)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `sourcing.sourcing_countries` | Sourcing Countries | LIST | MANY | RESEARCH | true | list of ISO 3166-1 alpha-2 codes | |
| `sourcing.current_supplier_type` | Current Supplier Type | TEXT | ONE | RESEARCH | true | rule: manufacturer/importer/distributor conclusions need min_source_categories 3 where available; never from a listing alone | |
| `sourcing.certifications_compliance_requirements` | Certifications / Compliance Requirements | LIST | MANY | RESEARCH | true |  | |
| `sourcing.supplier_switching_signal` | Supplier Switching Signal | TEXT | ONE | RESEARCH | true |  | |

### BRAND_MARKETING_INTELLIGENCE (5)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `brand.private_label_own_brand` | Private Label / Own Brand | TEXT | ONE | RESEARCH | true |  | |
| `brand.target_customer_segment` | Target Customer Segment | TEXT | ONE | RESEARCH | true |  | |
| `brand.price_positioning` | Price Positioning | TEXT | ONE | RESEARCH | true |  | |
| `brand.product_positioning` | Product Positioning | TEXT | ONE | RESEARCH | true |  | |
| `brand.sustainability_positioning` | Sustainability Positioning | TEXT | ONE | RESEARCH | true |  | |

### COMPETITION_INTELLIGENCE (2)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `competition.main_competitor_brands` | Main Competitor Brands | LIST | MANY | RESEARCH | true | also CompanyRelationship COMPETITOR_OF | |
| `competition.competitive_situation` | Competitive Situation | LONG_TEXT | ONE | RESEARCH | true |  | |

### OPPORTUNITY_SALES_RECOMMENDATION (46)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `opportunity.prospect_potential` | Prospect Potential | TEXT | ONE | DERIVED | false | flag: label ambiguous; proposed as a derived view of OpportunityScore (no score exists until a ScoringConfig is approved) | |
| `opportunity.lead_score` | Lead Score | NUMBER | ONE | DERIVED | false | derived from OpportunityScore; flag: not one of the 11 mandated dimensions | |
| `opportunity.research_confidence` | Research Confidence | NUMBER | ONE | DERIVED | false | derived from claim confidence / DATA_EVIDENCE_CONFIDENCE component | |
| `opportunity.last_researched_date` | Last Researched Date | DATETIME | ONE | DERIVED | false | derived from latest ResearchRun | |
| `opportunity.likely_buying_need` | Likely Buying Need | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED); never presented as buyer intent | |
| `opportunity.research_status` | Research Status | TEXT | ONE | DERIVED | false | derived from ResearchRun status and open ResearchGap rows | |
| `opportunity.products_we_can_supply` | Products We Can Supply | LIST | MANY | RESEARCH | false | recommendation from TanshuCapability match; also ProductOpportunity | |
| `opportunity.product_customer_fit` | Product–Customer Fit | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.likely_annual_purchase_potential` | Likely Annual Purchase Potential | TEXT | ONE | RESEARCH | false | estimate (INFERRED); range text until banding agreed | |
| `opportunity.estimated_order_size` | Estimated Order Size | TEXT | ONE | RESEARCH | false | estimate (INFERRED) | |
| `opportunity.expected_moq` | Expected MOQ | NUMBER | ONE | RESEARCH | false | estimate (INFERRED) | |
| `opportunity.expected_buying_frequency` | Expected Buying Frequency | TEXT | ONE | RESEARCH | false | estimate (INFERRED) | |
| `opportunity.potential_india_sourcing_opportunity` | Potential India Sourcing Opportunity | TEXT | ONE | RESEARCH | false | recommendation (INFERRED); flag: value list not defined | |
| `opportunity.new_category_opportunity` | New Category Opportunity | TEXT | ONE | RESEARCH | false | recommendation; also ProductOpportunity WHITE_SPACE | |
| `opportunity.private_label_opportunity` | Private Label Opportunity | TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.oem_opportunity` | OEM Opportunity | TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.urgency_buying_timing` | Urgency / Buying Timing | TEXT | ONE | RESEARCH | false | recommendation (INFERRED); also ActionSuggestion TIMING | |
| `opportunity.ideal_customer_fit_score` | Ideal Customer Fit Score | NUMBER | ONE | DERIVED | false | derived from OpportunityScore; flag: UI dimension set differs from the 11 mandated (conflict 14.4 #2) | |
| `opportunity.product_fit_score` | Product Fit Score | NUMBER | ONE | DERIVED | false | derived; maps to PRODUCT_FIT component | |
| `opportunity.volume_potential_score` | Volume Potential Score | NUMBER | ONE | DERIVED | false | derived; flag: no matching mandated dimension | |
| `opportunity.buying_signal_score` | Buying Signal Score | NUMBER | ONE | DERIVED | false | derived; flag: closest mandated dimension GROWTH_TRIGGER | |
| `opportunity.decision_maker_accessibility_score` | Decision-Maker Accessibility Score | NUMBER | ONE | DERIVED | false | derived; maps to DECISION_MAKER_ACCESS component | |
| `opportunity.strategic_value_score` | Strategic Value Score | NUMBER | ONE | DERIVED | false | derived; flag: no matching mandated dimension | |
| `opportunity.sales_priority` | Sales Priority | TEXT | ONE | DERIVED | false | derived from OpportunityScore.priority_tier; thresholds undefined | |
| `opportunity.sales_thesis` | Sales Thesis | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.why_us` | Why Us | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED); compares against TanshuCapability | |
| `opportunity.recommended_product_selection` | Recommended Product Selection | LIST | MANY | RESEARCH | false | recommendation; also ProductOpportunity | |
| `opportunity.recommended_sales_angle` | Recommended Sales Angle | LONG_TEXT | ONE | RESEARCH | false | recommendation; also ActionSuggestion APPROACH | |
| `opportunity.key_customer_pain_point` | Key Customer Pain Point | TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.likely_objections` | Likely Objections | LIST | MANY | RESEARCH | false | predicted objections (INFERRED); distinct from the logged 'Objection' note field | |
| `opportunity.recommended_offer` | Recommended Offer | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.recommended_moq` | Recommended MOQ | NUMBER | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.recommended_price_position` | Recommended Price Position | TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.recommended_sample_strategy` | Recommended Sample Strategy | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED) | |
| `opportunity.recommended_outreach_channel` | Recommended Outreach Channel | LIST | MANY | RESEARCH | false | recommendation; values from Channel enum; also ActionSuggestion APPROACH | |
| `opportunity.recommended_outreach_sequence` | Recommended Outreach Sequence | LONG_TEXT | ONE | RESEARCH | false | recommendation (INFERRED); a draft for a human, never sent by the system | |
| `opportunity.next_best_action` | Next Best Action | TEXT | ONE | RESEARCH | false | recommendation; also ActionSuggestion NEXT_ACTION; distinct from the derived 'Next Action' | |
| `opportunity.best_email_day_range` | Best Email Day Range | TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion TIMING (suggested_window); UI mislabels as Team / CRM | |
| `opportunity.suggested_email_time_utc` | Suggested Email Time UTC | TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion TIMING; UI mislabels as Team / CRM | |
| `opportunity.best_whatsapp_day_range` | Best WhatsApp Day Range | TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion TIMING; UI mislabels as Team / CRM | |
| `opportunity.suggested_whatsapp_time_utc` | Suggested WhatsApp Time UTC | TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion TIMING; UI mislabels as Team / CRM | |
| `opportunity.email_outreach_template` | Email Outreach Template | LONG_TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion OPENING_MESSAGE; a draft only | |
| `opportunity.whatsapp_outreach_template` | WhatsApp Outreach Template | LONG_TEXT | ONE | RESEARCH | false | recommendation; ActionSuggestion OPENING_MESSAGE; a draft only | |
| `opportunity.account_fit_score` | Account Fit Score | NUMBER | ONE | DERIVED | false | derived from OpportunityScore; flag: UI dimension set differs from the 11 mandated | |
| `opportunity.buying_intent_score` | Buying Intent Score | NUMBER | ONE | DERIVED | false | derived; flag: 'intent' must never be inferred from a listing or a recommendation | |
| `opportunity.opportunity_score` | Opportunity Score | NUMBER | ONE | DERIVED | false | derived: OpportunityScore.overall_score; absent until a ScoringConfig is approved | |

### BUSINESS_EVENTS_TRIGGERS (5)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `events.recent_product_launches` | Recent Product Launches | LIST | MANY | RESEARCH | true | also BusinessEvent PRODUCT_LAUNCH | |
| `events.recent_expansion` | Recent Expansion | LIST | MANY | RESEARCH | true | also BusinessEvent EXPANSION / NEW_STORES | |
| `events.evidence_of_buying_trigger` | Evidence of Buying Trigger | LONG_TEXT | ONE | RESEARCH | true | also BusinessEvent is_buying_trigger | |
| `events.buying_trigger` | Buying Trigger | TEXT | ONE | RESEARCH | true | overlaps 'Evidence of Buying Trigger' and BusinessEvent.is_buying_trigger; sign-off S-8 | |
| `events.recent_trade_fairs` | Recent Trade Fairs | LIST | MANY | RESEARCH | true | also BusinessEvent TRADE_FAIR; added with the TRADE_FAIR research step (owner decision 2026-11-24) | |

### IMPORT_TRADE_INTELLIGENCE (1)

| Key | Label | Type | Card. | Owner | User entry | Notes | Your answer |
|---|---|---|---|---|---|---|---|
| `trade.recent_sourcing_signals` | Recent Sourcing Signals | LONG_TEXT | ONE | RESEARCH | true | trade-data sources need licence review; also BusinessEvent SOURCING_CHANGE | |
