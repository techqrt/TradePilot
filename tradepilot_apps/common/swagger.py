from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse

from tradepilot.config import configurations

ERROR_RESPONSES = {
    400: OpenApiResponse(description="Validation error"),
    401: OpenApiResponse(description="Authentication required or token invalid"),
    403: OpenApiResponse(description="Not allowed"),
    404: OpenApiResponse(description="Record not found"),
    409: OpenApiResponse(description="Conflict or business rule violated"),
}
THROTTLED_RESPONSE = OpenApiResponse(description="Too many requests; the Retry-After header says how many seconds to wait")


class SwaggerPage:
    @staticmethod
    def response(description: str = "Success", response=None, throttled: bool = False, success: int = 200) -> dict:
        """`success` is the status of a good answer (201 for a create, 202 for a request that is only received);
        `throttled` is for routes that carry a throttle: they can also answer 429."""
        extra = {429: THROTTLED_RESPONSE} if throttled else {}
        return {success: OpenApiResponse(description=description, response=response), **ERROR_RESPONSES, **extra}

    @staticmethod
    def get_parameters() -> list[OpenApiParameter]:
        return [
            OpenApiParameter(
                name="values",
                description="Comma separated response fields to return",
                required=False,
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
            )
        ]

    @staticmethod
    def get_all_parameters(filter_keys: list[str] | None = None) -> list[OpenApiParameter]:
        return [
            *SwaggerPage.get_parameters(),
            OpenApiParameter(
                name="page_num", description="Page number", required=False,
                type=OpenApiTypes.INT, location=OpenApiParameter.QUERY, default=1,
            ),
            OpenApiParameter(
                name="limit", description=f"Rows per page, 1 to {configurations.pagination_max_limit}",
                required=False, type=OpenApiTypes.INT, location=OpenApiParameter.QUERY,
                default=configurations.pagination_count,
            ),
            OpenApiParameter(
                name="sort_by", description="Response field to sort by", required=False,
                type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            ),
            OpenApiParameter(
                name="sort_order", description="Sort direction", required=False,
                type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=["asc", "desc"],
            ),
            OpenApiParameter(
                name="filter_key", description="Response field to filter by", required=False,
                type=OpenApiTypes.STR, location=OpenApiParameter.QUERY, enum=filter_keys,
            ),
            OpenApiParameter(
                name="filter_value", description="Value the filter field must equal", required=False,
                type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            ),
            OpenApiParameter(
                name="search_key", description="Text to search for", required=False,
                type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            ),
            OpenApiParameter(
                name="from_date", description="Created on or after this date (format DD-MM-YY)",
                required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            ),
            OpenApiParameter(
                name="to_date", description="Created on or before this date (format DD-MM-YY)",
                required=False, type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            ),
        ]
