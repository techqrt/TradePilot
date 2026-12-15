"""Reads a company's own website for research. The domain is typed by a person (or suggested by a model), so this is a
security boundary: the server must never be made to fetch an internal address. Rules, all enforced here:

- http and https only, ports 80 and 443 only, no user name or password in the address;
- the host is resolved by us and EVERY address must be a public one; the connection is then made to that address
  (not to the name again), so the name cannot be re-pointed to an internal address between the check and the connection;
- the same checks run again on every redirect (at most 3);
- robots.txt is read and obeyed (a missing robots.txt allows; if the site fails while it is read, nothing is fetched and the failure is reported);
- no cookies, no credentials, no proxy from the environment, a size limit and a time limit;
- only text pages (HTML or plain text) are read, and PDF documents when the caller asks for them (text only; encrypted, image-only and
  broken files are refused).

One narrow exception to robots.txt is `resolve_grounding_link`: see its description."""

import hashlib
import io
import ipaddress
import logging
import re
import socket
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import httpx
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.common.models import ProviderCode, QueryOutcome
from tradepilot_apps.common.normalizers import normalize_domain

logger = logging.getLogger(__name__)

ALLOWED_PORTS = {80, 443}
MAX_REDIRECTS = 3
TEXT_TYPES = ("text/html", "text/plain", "application/xhtml+xml")
MAX_TEXT_CHARS = 12_000
PDF_TYPE = "application/pdf"
MAX_PDF_PAGES = 40
MAX_PDF_CHARS = 40_000
DEFAULT_ACCEPT = "text/html,text/plain;q=0.9"
PDF_ACCEPT = DEFAULT_ACCEPT + ",application/pdf;q=0.8"
GROUNDING_HOST = "vertexaisearch.cloud.google.com"
GROUNDING_PATH = "/grounding-api-redirect/"
MAX_REDIRECT_BODY = 50_000
MAX_ROBOTS_BYTES = 200_000
REDIRECTS = (301, 302, 303, 307, 308)
SKIPPED_TAGS = {"script", "style", "noscript", "svg", "template", "head"}
BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "section", "article", "header", "footer", "nav", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
TEAM_PAGE = re.compile(r"(team|leadership|people|management|founders?|our-people|executive|board|who-we-are|about)", re.I)
USEFUL_PAGE = re.compile(r"(about|company|who-we-are|our-story|story|contact|products?|brands?|stores?|where-to-buy|stockists?|locations?)", re.I)


class FetchRefused(Exception):
    """A page was not read. `code` is a short fixed word (it is what gets stored and logged, never page or server text)."""

    def __init__(self, code: str, outcome: str) -> None:
        super().__init__(code)
        self.code, self.outcome = code, outcome


def _refused(code: str) -> FetchRefused:
    return FetchRefused(code, QueryOutcome.RESTRICTED)  # we chose not to read it


def _unavailable(code: str) -> FetchRefused:
    return FetchRefused(code, QueryOutcome.UNAVAILABLE)  # the site did not answer well


@dataclass(frozen=True)
class FetchedPage:
    url: str
    host: str
    title: str
    headings: tuple[str, ...]
    text: str
    links: tuple[tuple[str, str], ...]
    content_hash: str
    fetched_at: object
    bytes_read: int
    status: int = 200
    origin: str = ""  # empty = the company's own website; a provider code = text we already hold from that provider


def resolve_addresses(host: str, port: int) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    except socket.gaierror as error:
        raise _unavailable("DNS") from error


def is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


class _PageParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self.headings: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._chunks: list[str] = []
        self._skip = 0
        self._in_title = False
        self._heading: list[str] | None = None
        self._link: tuple[str, list[str]] | None = None
        self.meta: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta":
            name = (attributes.get("name") or attributes.get("property") or "").lower()
            if name in ("description", "og:description", "og:site_name", "og:title") and attributes.get("content"):
                self.meta.append(attributes["content"])
            return
        if tag == "title":
            self._in_title = True
        if tag in SKIPPED_TAGS and tag != "head":
            self._skip += 1
        if tag in ("h1", "h2") and self._skip == 0:
            self._heading = []
        if tag == "a" and attributes.get("href"):
            self._link = (attributes["href"], [])
        if tag in BLOCK_TAGS:
            self._chunks.append(" ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in SKIPPED_TAGS and tag != "head" and self._skip:
            self._skip -= 1
        if tag in ("h1", "h2") and self._heading is not None:
            heading = " ".join("".join(self._heading).split())
            if heading and len(self.headings) < 12:
                self.headings.append(heading)
            self._heading = None
        if tag == "a" and self._link is not None:
            href, parts = self._link
            self.links.append((urljoin(self.base_url, href), " ".join("".join(parts).split())))
            self._link = None
        if tag in BLOCK_TAGS:
            self._chunks.append(" ")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip:
            return
        self._chunks.append(data)
        if self._heading is not None:
            self._heading.append(data)
        if self._link is not None:
            self._link[1].append(data)

    def text(self) -> str:
        return " ".join(" ".join(self._chunks).split())


class WebsiteFetcher:
    """Fetches pages under the rules in the module description. `resolver` and `transport` can be replaced in tests."""

    def __init__(self, *, user_agent: str | None = None, timeout: float | None = None, max_bytes: int | None = None,
                 resolver=resolve_addresses, transport: httpx.BaseTransport | None = None) -> None:
        self._agent = user_agent or configurations.website_fetch_user_agent
        self._timeout = timeout or configurations.website_fetch_timeout_seconds
        self._max_bytes = max_bytes or configurations.website_fetch_max_bytes
        self._resolve = resolver
        self._transport = transport
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}

    # ---- public ----

    def fetch(self, url: str, *, allow_pdf: bool = False) -> FetchedPage:
        started = time.monotonic()
        response = self._get(url, check_robots=True, limit=self._max_bytes, accept=PDF_ACCEPT if allow_pdf else DEFAULT_ACCEPT)
        content_type = response["headers"].get("content-type", "").split(";", 1)[0].strip().lower()
        if allow_pdf and content_type == PDF_TYPE:
            return self._read_pdf(response, started)
        if content_type not in TEXT_TYPES:
            raise _refused("NOT_TEXT")
        body = response["body"]
        charset = _charset(response["headers"].get("content-type", ""), body)
        html = body.decode(charset, errors="replace")
        parser = _PageParser(response["url"])
        if content_type == "text/plain":
            text, title, headings, links = " ".join(html.split()), "", [], []
        else:
            parser.feed(html)
            parser.close()
            text, title, headings, links = parser.text(), " ".join(parser.title.split()), parser.headings, parser.links
            if parser.meta:
                text = " ".join(parser.meta) + " " + text
        text = text[:MAX_TEXT_CHARS]
        host = urlsplit(response["url"]).hostname or ""
        logger.info("Website page read: duration_ms=%s bytes=%s", int((time.monotonic() - started) * 1000), len(body))
        return FetchedPage(
            url=response["url"], host=host, title=title[:500], headings=tuple(headings), text=text,
            links=tuple((link, label) for link, label in links if link.startswith(("http://", "https://"))),
            content_hash=hashlib.sha256(text.encode()).hexdigest(), fetched_at=timezone.now(), bytes_read=len(body), status=response["status"],
        )

    def resolve_grounding_link(self, url: str) -> str:
        """The address a Google citation link forwards to. Google's robots.txt disallows fetching these links, and everything else
        here obeys robots.txt, so this is a deliberate, narrow exception (owner decision, 2026-11-24; switch `RESOLVE_GROUNDING_LINKS`):
        only a link on exactly that host and path, ONE request, never followed, nothing read from the body, only the `Location`
        header. The page it points to is then read by `fetch` under every normal rule (its own robots.txt, public addresses only)."""
        parts = self._validate(url)
        if parts.scheme != "https" or (parts.hostname or "").lower() != GROUNDING_HOST or not parts.path.startswith(GROUNDING_PATH):
            raise _refused("NOT_A_CITATION_LINK")
        response = self._request(parts, self._public_addresses(parts), MAX_REDIRECT_BODY, DEFAULT_ACCEPT)
        location = response["headers"].get("location", "")
        if response["status"] not in REDIRECTS or not location:
            raise _unavailable("NO_REDIRECT")
        target = self._validate(urljoin(url, location))  # http or https, a public-looking address, nothing else
        return target.geturl()

    @staticmethod
    def _read_pdf(response: dict, started: float) -> FetchedPage:
        """Text of a PDF, with the same size limits as a page. Encrypted, image-only (no text) and broken files are refused; nothing
        from inside the file ever reaches the log."""
        from pypdf import PdfReader

        body = response["body"]
        try:
            reader = PdfReader(io.BytesIO(body), strict=False)
            if reader.is_encrypted:
                raise _refused("PDF_ENCRYPTED")
            pieces, total = [], 0
            for page in list(reader.pages)[:MAX_PDF_PAGES]:
                piece = page.extract_text() or ""
                pieces.append(piece)
                total += len(piece)
                if total > MAX_PDF_CHARS:
                    break
            metadata_title = (reader.metadata.title if reader.metadata else "") or ""
        except FetchRefused:
            raise
        except Exception as error:  # noqa: BLE001 - a hostile or broken file must never take the worker down
            logger.info("A PDF could not be read: %s", type(error).__name__)
            raise _refused("PDF_UNREADABLE") from error
        text = " ".join(" ".join(pieces).split())[:MAX_PDF_CHARS]
        if not text:
            raise _refused("PDF_NO_TEXT")
        url = response["url"]
        title = " ".join(str(metadata_title).split()) or (urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1] or urlsplit(url).hostname or "")
        logger.info("PDF read: duration_ms=%s bytes=%s", int((time.monotonic() - started) * 1000), len(body))
        return FetchedPage(
            url=url, host=urlsplit(url).hostname or "", title=title[:500], headings=(), text=text, links=(),
            content_hash=hashlib.sha256(text.encode()).hexdigest(), fetched_at=timezone.now(), bytes_read=len(body), status=response["status"],
        )

    # ---- the safe request loop ----

    def _get(self, url: str, *, check_robots: bool, limit: int, accept: str = DEFAULT_ACCEPT) -> dict:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            parts = self._validate(current)
            addresses = self._public_addresses(parts)
            if check_robots and not self._allowed_by_robots(parts, addresses):
                raise _refused("ROBOTS")
            response = self._request(parts, addresses, limit, accept)
            if response["status"] in REDIRECTS and response["headers"].get("location"):
                current = urljoin(current, response["headers"]["location"])
                continue
            if response["status"] in (404, 410):
                raise FetchRefused("HTTP_404", QueryOutcome.NO_MATCH)
            if response["status"] >= 500:
                raise _unavailable("HTTP_5XX")
            if response["status"] >= 400:
                raise FetchRefused("HTTP_4XX", QueryOutcome.RESTRICTED)
            response["url"] = current
            return response
        raise _refused("TOO_MANY_REDIRECTS")

    def _validate(self, url: str):
        try:
            parts = urlsplit(url.strip())
            port = parts.port
        except ValueError as error:
            raise _refused("BAD_URL") from error
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise _refused("BAD_URL")
        if (port or (443 if parts.scheme == "https" else 80)) not in ALLOWED_PORTS:
            raise _refused("BAD_PORT")
        return parts

    def _public_addresses(self, parts) -> list[str]:
        host = parts.hostname
        port = parts.port or (443 if parts.scheme == "https" else 80)
        literal = host if _is_ip_literal(host) else None
        addresses = [literal] if literal else self._resolve(host, port)
        if not addresses or not all(is_public_address(address) for address in addresses):
            raise _refused("PRIVATE_ADDRESS")  # one internal address among the answers is enough to refuse
        return list(addresses)

    def _request(self, parts, addresses: list[str], limit: int, accept: str = DEFAULT_ACCEPT) -> dict:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        host_header = parts.hostname if port in ALLOWED_PORTS and parts.port is None else f"{parts.hostname}:{port}"
        failure: FetchRefused | None = None
        for address in addresses[:3]:
            literal = f"[{address}]" if ":" in address else address
            target = f"{parts.scheme}://{literal}:{port}{path}"
            headers = {"Host": host_header, "User-Agent": self._agent, "Accept": accept, "Accept-Encoding": "identity"}
            try:
                with httpx.Client(transport=self._transport, timeout=self._timeout, follow_redirects=False, trust_env=False) as client:
                    with client.stream("GET", target, headers=headers, extensions={"sni_hostname": parts.hostname}) as response:
                        body = bytearray()
                        for chunk in response.iter_bytes():
                            body.extend(chunk)
                            if len(body) > limit:
                                raise _refused("TOO_BIG")
                        return {"status": response.status_code, "headers": {k.lower(): v for k, v in response.headers.items()}, "body": bytes(body)}
            except httpx.InvalidURL as error:  # a malformed Location header: httpx raises before we can look at it
                raise _refused("BAD_URL") from error
            except httpx.TimeoutException as error:
                raise _unavailable("TIMEOUT") from error
            except httpx.TransportError:
                failure = _unavailable("CONNECT")  # try the next address of the site
        raise failure or _unavailable("CONNECT")

    # ---- robots.txt ----

    def _allowed_by_robots(self, parts, addresses) -> bool:
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._read_robots(origin)
        rules = self._robots[origin]
        if rules is None:
            return False  # robots.txt could not be read because the site fails: do not read the site
        return rules.can_fetch(self._agent.split("/", 1)[0], parts.geturl())

    def _read_robots(self, origin: str) -> robotparser.RobotFileParser | None:
        rules = robotparser.RobotFileParser()
        try:
            response = self._get(f"{origin}/robots.txt", check_robots=False, limit=MAX_ROBOTS_BYTES)
        except FetchRefused as refused:
            if refused.code in ("HTTP_404", "HTTP_4XX"):
                rules.parse([])  # no usable robots.txt: no restrictions
                return rules
            if refused.outcome == QueryOutcome.UNAVAILABLE:
                raise  # the site is down or failing: say so, and do not read it (robots.txt could not be checked)
            return None  # robots.txt tried to send us somewhere we refuse to go: treat the site as closed
        rules.parse(response["body"].decode("utf-8", errors="replace").splitlines())
        return rules


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _charset(content_type: str, body: bytes) -> str:
    match = re.search(r"charset=([\w-]+)", content_type, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:2048], re.I)
    name = match.group(1) if match else "utf-8"
    name = name.decode() if isinstance(name, bytes) else name
    try:
        "".encode(name)
        return name
    except LookupError:
        return "utf-8"


def pick_pages(home: FetchedPage, limit: int = 2, pattern: re.Pattern | None = None) -> list[str]:
    """Up to `limit` more pages of the same site worth reading (about, contact, products, stores...), or the ones that match
    `pattern` when a step looks for something particular (the team page)."""
    wanted = pattern or USEFUL_PAGE
    own = normalize_domain(home.host)
    chosen: list[str] = []
    for link, label in home.links:
        parts = urlsplit(link)
        if normalize_domain(parts.hostname or "") != own or link.split("#")[0].rstrip("/") == home.url.split("#")[0].rstrip("/"):
            continue
        if wanted.search(parts.path) or wanted.search(label):
            clean = link.split("#")[0]
            if clean not in chosen:
                chosen.append(clean)
        if len(chosen) >= limit:
            break
    return chosen


@dataclass
class PageResult:
    page: FetchedPage | None = None
    refusal: FetchRefused | None = None


class WebsiteReader:
    """The fetcher plus the call log: one `ProviderCallLog` row per page with the outcome, duration and byte count, never
    the address or any text."""

    def __init__(self, fetcher: WebsiteFetcher | None = None) -> None:
        self._fetcher = fetcher or WebsiteFetcher()

    def read(self, url: str, *, run=None, step=None, label: str = "website.page", allow_pdf: bool = False) -> PageResult:
        from tradepilot_apps.research.models import CallKind, ProviderCallLog

        started = time.monotonic()
        result = PageResult()
        try:
            result.page = self._fetcher.fetch(url, allow_pdf=allow_pdf)
            outcome, code, size = QueryOutcome.FOUND, 200, result.page.bytes_read
        except FetchRefused as refused:
            result.refusal = refused
            outcome, code, size = refused.outcome, None, 0
        ProviderCallLog.objects.create(
            provider_code=ProviderCode.WEBSITE_FETCH, endpoint_name="website:fetch", status_code=code, outcome=outcome,
            duration_ms=int((time.monotonic() - started) * 1000),
            request_summary=f"bytes={size} reason={result.refusal.code if result.refusal else 'ok'}",
            run=run, step=step, kind=CallKind.FETCH, prompt_label=label[:60], is_priced=True,  # reading a page costs nothing
        )
        return result

    def resolve(self, url: str, *, run=None, step=None, label: str = "grounding.resolve") -> str | None:
        """The real address behind a Google citation link, or None (then nothing is read). One call-log row, outcome only."""
        from tradepilot_apps.research.models import CallKind, ProviderCallLog

        started = time.monotonic()
        address, reason = None, "ok"
        try:
            address = self._fetcher.resolve_grounding_link(url)
        except FetchRefused as refused:
            reason = refused.code
        ProviderCallLog.objects.create(
            provider_code=ProviderCode.WEBSITE_FETCH, endpoint_name="website:resolve-citation", status_code=302 if address else None,
            outcome=QueryOutcome.FOUND if address else QueryOutcome.UNAVAILABLE, duration_ms=int((time.monotonic() - started) * 1000),
            request_summary=f"reason={reason}", run=run, step=step, kind=CallKind.FETCH, prompt_label=label[:60], is_priced=True,
        )
        return address
