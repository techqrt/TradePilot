from django.core.paginator import EmptyPage, Paginator

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ValidationErrors


def paginate(rows: list, page_num: int, limit: int) -> tuple[list, int, int]:
    """Returns (rows of the page, total pages, total rows). An empty result is one empty page;
    asking for a page beyond the last one is a client error, not an empty list."""
    paginator = Paginator(rows, limit)
    try:
        page = paginator.page(page_num)
    except EmptyPage as error:
        raise ValidationErrors([{"page_num": [Constants.page_num_exceeded]}]) from error
    return list(page.object_list), paginator.num_pages, paginator.count
