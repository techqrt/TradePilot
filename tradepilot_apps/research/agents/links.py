"""Facts that are a link on the company's own pages. No model is needed: the link is either on the page or it is not, and the
address itself is the evidence."""

import re
from urllib.parse import urlsplit

from tradepilot_apps.common.normalizers import normalize_domain
from tradepilot_apps.research.providers.website import FetchedPage

STORE_PATH = re.compile(r"^/(shop|store|buy|cart)(/|$)", re.I)
CHECKOUT_PATH = re.compile(r"^/(cart|checkout)(/|$)", re.I)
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


SOCIAL_NOT_PROFILES = {"sharer", "sharer.php", "share", "share.php", "plugins", "dialog", "tr", "events", "groups", "watch", "hashtag",
                       "intent", "home", "search", "login", "privacy", "policies", "profile.php", "pages", "p", "story.php", "i"}


def _find_profile_link(pages: list[FetchedPage], sites: tuple[str, ...], canonical: str) -> tuple[str, FetchedPage] | None:
    for page in pages:
        for link, _label in page.links:
            parts = urlsplit(link)
            host = normalize_domain(parts.hostname or "")
            segments = [segment for segment in parts.path.split("/") if segment]
            if host in sites and segments and segments[0].lower() not in SOCIAL_NOT_PROFILES:
                return f"https://www.{canonical}/{segments[0]}", page
    return None


def find_facebook_page(pages: list[FetchedPage]) -> tuple[str, FetchedPage] | None:
    """The first link to a Facebook page (not a share button or a plugin)."""
    return _find_profile_link(pages, ("facebook.com",), "facebook.com")


def find_twitter_page(pages: list[FetchedPage]) -> tuple[str, FetchedPage] | None:
    """The first link to an X / Twitter account (not a share button)."""
    return _find_profile_link(pages, ("twitter.com", "x.com"), "x.com")


def find_checkout(pages: list[FetchedPage], domain: str) -> tuple[str, FetchedPage] | None:
    """A link that shows the company sells online itself: a cart or checkout page on its site, a shop sub-domain, or a hosted shop."""
    own = normalize_domain(domain)
    for page in pages:
        for link, _label in page.links:
            parts = urlsplit(link)
            host = normalize_domain(parts.hostname or "")
            on_site = host == own or host.endswith("." + own)
            if STORE_PLATFORM.search(host) or (on_site and (CHECKOUT_PATH.match(parts.path or "") or (host != own and host.split(".")[0] in ("shop", "store")))):
                return link, page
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
            if CHECKOUT_PATH.match(parts.path or ""):
                clean = f"{parts.scheme}://{parts.netloc}"  # the shop is the site, not its cart page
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
