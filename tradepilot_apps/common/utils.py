from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from tradepilot.config import configurations
from tradepilot.constants import Constants


class Utils:
    def __init__(self) -> None:
        self.validation_error = Constants.validation_error

    @staticmethod
    def success_response_data(message: str | None, data: list | dict | None = None) -> dict:
        response = {"status": True}
        if message is not None:
            response["message"] = message
        if data is not None:
            response["data"] = data
        return response

    @staticmethod
    def error_response_data(message: str, error: list) -> dict:
        return {"status": False, "message": message, "error": error}

    @staticmethod
    def env_exception_handler(message: str) -> str:
        """Raw exception text is only ever shown when DEBUG is on."""
        return message if configurations.debug else Constants.server_error

    @staticmethod
    def with_page_number(url: str, page_num: int) -> str:
        parts = urlsplit(url)
        query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key != "page_num"]
        query.append(("page_num", str(page_num)))
        return urlunsplit(parts._replace(query=urlencode(query)))

    @staticmethod
    def add_page_parameter(
        final_data: list,
        page_num: int,
        total_page: int,
        present_url: str | None,
        next_page_required: bool = True,
        total_count: int | None = None,
    ) -> dict:
        """Wrap a page of rows with paging info. Links are skipped when there is no URL to build them from."""
        to_return: dict = {"data": final_data, "presentPage": page_num, "totalPage": total_page}
        if total_count is not None:
            to_return["totalCount"] = total_count
        if present_url is None or total_page <= 1:
            return to_return
        if next_page_required and page_num < total_page:
            to_return["nextPageUrl"] = Utils.with_page_number(present_url, page_num + 1)
        if page_num > 1:
            to_return["previousPageUrl"] = Utils.with_page_number(present_url, page_num - 1)
        return to_return

    @staticmethod
    def get_query_params(request: Request) -> dict:
        return request.query_params.dict()

    def validator(self, serializer) -> bool | Response:
        """Returns True when valid, otherwise a ready-made 400 response."""
        if serializer.is_valid():
            return True
        response_data = Utils.error_response_data(message=self.validation_error, error=[serializer.errors])
        return Response(response_data, status.HTTP_400_BAD_REQUEST)
