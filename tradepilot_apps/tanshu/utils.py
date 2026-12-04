from tradepilot_apps.common.mapper import ColumnMapper


class CapabilityUtils(ColumnMapper):
    """`is_active` is not mapped: only active capabilities are ever shown."""

    mapped_columns_name = {
        "capability_id": "capabilityId", "category": "category", "product_name": "productName", "description": "description",
        "materials": "materials", "moq_min": "moqMin", "moq_max": "moqMax", "price_min": "priceMin", "price_max": "priceMax",
        "price_currency": "priceCurrency", "target_markets": "targetMarkets", "certifications": "certifications",
        "differentiators": "differentiators", "lead_time_days": "leadTimeDays", "created_by_id": "createdById",
        "created_by__name": "createdByName", "created_at": "createdAt", "updated_at": "updatedAt",
    }


class ProfileUtils(ColumnMapper):
    mapped_columns_name = {
        "company_name": "companyName", "website": "website", "overview": "overview", "target_customer_types": "targetCustomerTypes",
        "target_markets": "targetMarkets", "sales_strengths": "salesStrengths", "sourcing_strengths": "sourcingStrengths",
        "updated_by__name": "updatedByName", "updated_at": "updatedAt",
    }
