"""Facts that are a link on the company's own pages. No model is needed: the link is either on the page or it is not, and the
address itself is the evidence."""

import re
from urllib.parse import urlsplit

from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.research.providers.website import FetchedPage

STORE_PATH = re.compile(r"^/(shop|store|collections|buy|cart)(/|$)", re.I)
STORE_LABEL = re.compile(r"\b(shop now|shop online|online store|buy online|buy now|webshop)\b", re.I)
STORE_PLATFORM = re.compile(r"(^|\.)myshopify\.com$", re.I)


def find_linkedin_company(pages: list[FetchedPage]) -> tuple[str, FetchedPage] | None:
    """The first link to a LinkedIn company page (linkedin.com/company/<name>), without the tracking part of the address."""
    for page in pages:
        for link, _label in page.links:
            parts = urlsplit(link)
            host = (parts.hostname or "").lower()
            segments = [segment for segment in parts.path.split("/") if segment]
            if (host == "linkedin.com" or host.endswith(".linkedin.com")) and len(segments) >= 2 and segments[0].lower() == "company":
                return f"https://www.linkedin.com/company/{segments[1]}", page
    return None


def find_online_store(pages: list[FetchedPage], domain: str) -> tuple[str, FetchedPage] | None:
    """The company's online shop: a shop or store sub-domain, a shop page on its own site, or a hosted shop (myshopify.com).
    A link to a retailer's page that sells the products is NOT the company's own store."""
    own = normalize_domain(domain)
    ranked: list[tuple[int, str, FetchedPage]] = []
    for page in pages:
        for link, label in page.links:
            parts = urlsplit(link)
            host = normalize_domain(parts.hostname or "")
            on_site = host == own or host.endswith("." + own)
            clean = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/") or link
            if on_site and host.split(".")[0] in ("shop", "store") and host != own:
                ranked.append((0, clean, page))
            elif STORE_PLATFORM.search(host):
                ranked.append((1, clean, page))
            elif on_site and STORE_PATH.match(parts.path or ""):
                ranked.append((2, clean, page))
            elif on_site and STORE_LABEL.search(label or ""):
                ranked.append((3, clean, page))
    if not ranked:
        return None
    _, url, page = min(ranked, key=lambda item: item[0])
    return url, page
