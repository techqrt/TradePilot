from tradepilot_apps.common.mapper import ColumnMapper


class ImportBatchUtils(ColumnMapper):
    mapped_columns_name = {
        "batch_id": "batchId", "file_name": "fileName", "row_count": "rowCount", "status": "status", "columns": "columns",
        "mapping": "mapping", "imported_count": "importedCount", "skipped_count": "skippedCount", "failed_count": "failedCount",
        "created_by_id": "createdById", "created_by__name": "createdByName", "created_at": "createdAt", "updated_at": "updatedAt",
    }


class ImportRowUtils(ColumnMapper):
    mapped_columns_name = {
        "row_id": "rowId", "row_number": "rowNumber", "state": "state", "values": "values", "errors": "errors",
        "duplicate": "duplicate", "company_id": "companyId",
    }
