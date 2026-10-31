from tradepilot_apps.common.mapper import ColumnMapper


class FieldUtils(ColumnMapper):
    mapped_columns_name = {
        "field_definition_id": "fieldDefinitionId",
        "field_key": "fieldKey",
        "label": "label",
        "module": "module",
        "ui_group": "uiGroup",
        "data_type": "dataType",
        "cardinality": "cardinality",
        "enum_values": "enumValues",
        "owner_type": "ownerType",
        "allow_user_entry": "allowUserEntry",
        "is_required_for_stop": "isRequiredForStop",
        "required_confidence": "requiredConfidence",
        "min_source_categories": "minSourceCategories",
        "description": "description",
        "dictionary_status": "dictionaryStatus",
        "version": "version",
        "sort_order": "sortOrder",
        "approved_by_id": "approvedById",
        "approved_at": "approvedAt",
        "created_at": "createdAt",
        "updated_at": "updatedAt",
    }
