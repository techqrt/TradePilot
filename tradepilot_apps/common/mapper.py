from typing import Any

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ValidationErrors


class ColumnMapper:
    """Maps database column names to camelCase API names. One implementation for every app.

    Subclass it per entity and fill `mapped_columns_name`. A dotted API name such as
    `owner.name` becomes a nested object. Only mapped columns ever reach the response, and
    only mapped API names are accepted for `values`, `sort_by` and `filter_key`.
    """

    mapped_columns_name: dict[str, str] = {}

    def __init__(self, columns_required: list[str] | None = None) -> None:
        self.columns_required = columns_required or []
        self._api_to_db = {api_name: db_column for db_column, api_name in self.mapped_columns_name.items()}
        for api_name in self.columns_required:
            self.db_column_for(api_name)

    @property
    def db_columns(self) -> list[str]:
        """Database columns to pass to `.values(...)`."""
        if not self.columns_required:
            return list(self.mapped_columns_name)
        return [self._api_to_db[api_name] for api_name in self.columns_required]

    def db_column_for(self, api_name: str) -> str:
        """Resolve an API name to its database column, rejecting anything that is not mapped."""
        if api_name not in self._api_to_db:
            raise ValidationErrors([f"{Constants.invalid_column}: {api_name}"])
        return self._api_to_db[api_name]

    def ordering_for(self, sort_by: str, descending: bool) -> str | None:
        """The `order_by` column for an API name (`-column` when descending), or None to use the model's default."""
        if not sort_by:
            return None
        column = self.db_column_for(sort_by)
        return f"-{column}" if descending else column

    def filter_column_for(self, filter_key: str) -> str:
        """The database column for an API `filter_key`; blank stays blank (no filter)."""
        return self.db_column_for(filter_key) if filter_key else ""

    def mapper(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        columns = self.db_columns
        return [self._map_row(row, columns) for row in rows]

    def _map_row(self, row: dict[str, Any], columns: list[str]) -> dict[str, Any]:
        mapped: dict[str, Any] = {}
        for db_column in columns:
            if db_column in row:
                self._assign(mapped, self.mapped_columns_name[db_column], row[db_column])
        return mapped

    @staticmethod
    def _assign(target: dict[str, Any], dotted_name: str, value: Any) -> None:
        *parents, leaf = dotted_name.split(".")
        for part in parents:
            target = target.setdefault(part, {})
        target[leaf] = value
