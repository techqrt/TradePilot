import httpx
from django.test import SimpleTestCase, TestCase

from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.models import ProviderCallLog
from tradepilot_apps.research.providers.website import (
    FetchRefused, WebsiteFetcher, WebsiteReader, is_public_address, pick_pages, resolve_addresses,
)

PUBLIC = "93.184.216.34"
HTML = """<html><head><title> Park Life Designs | Home </title><meta name="description" content="Wall art and planters">
<style>.x{color:red}</style><script>var secret = "SCRIPT-TEXT";</script></head>
<body><h1>Park Life Designs</h1><nav><a href="/about-us">About us</a> <a href="/shop/products">Products</a>
<a href="https://other.example/about">Elsewhere</a> <a href="/privacy">Privacy</a></nav>
<p>We supply wall art to retailers.</p><noscript>NOSCRIPT-TEXT</noscript></body></html>"""


def resolver(table=None):
    table = {"example.com": [PUBLIC], "www.example.com": [PUBLIC], **(table or {})}

    def resolve(host, port):
        if host not in table:
            raise FetchRefused("DNS", QueryOutcome.UNAVAILABLE)
        return table[host]
    return resolve


class Site:
    """A stand-in web: maps (host, path) to a response and records every request that reached the network layer."""

    def __init__(self, pages=None, robots=None) -> None:
        self.pages = pages or {"/": (200, {"content-type": "text/html; charset=utf-8"}, HTML)}
        self.robots = robots
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/robots.txt":
            if self.robots is None:
                return httpx.Response(404)
            status, body = self.robots
            return httpx.Response(status, content=body, headers={"content-type": "text/plain"})
        page = self.pages.get(path)
        if page is None:
            return httpx.Response(404)
        status, headers, body = page
        return httpx.Response(status, headers=headers, content=body if isinstance(body, bytes) else body.encode())

    def fetcher(self, **options) -> WebsiteFetcher:
        options.setdefault("resolver", resolver())
        return WebsiteFetcher(user_agent="TradePilotResearch/1.0", timeout=5, max_bytes=options.pop("max_bytes", 50_000), transport=httpx.MockTransport(self), **options)

    def page_requests(self):
        return [r for r in self.requests if r.url.path != "/robots.txt"]


def refused_code(test, fetcher, url) -> str:
    with test.assertRaises(FetchRefused) as raised:
        fetcher.fetch(url)
    return raised.exception.code


class AddressRulesTests(SimpleTestCase):
    def test_only_public_addresses_pass(self) -> None:
        for good in ("93.184.216.34", "8.8.8.8", "2606:4700:4700::1111"):
            self.assertTrue(is_public_address(good), good)
        for bad in ("127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
                    "::1", "fe80::1", "fc00::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "not-an-address", ""):
            self.assertFalse(is_public_address(bad), bad)


class RefusalTests(SimpleTestCase):
    def test_bad_addresses_never_reach_the_network(self) -> None:
        site = Site()
        fetcher = site.fetcher()
        cases = {
            "ftp://example.com/": "BAD_URL", "file:///etc/passwd": "BAD_URL", "javascript:alert(1)": "BAD_URL", "//example.com/": "BAD_URL",
            "http://user:pass@example.com/": "BAD_URL", "http://:80/": "BAD_URL", "": "BAD_URL", "http://example.com:99999/": "BAD_URL",
            "http://example.com:22/": "BAD_PORT", "https://example.com:8443/": "BAD_PORT", "http://example.com:8080/": "BAD_PORT",
        }
        for url, code in cases.items():
            with self.subTest(url=url):
                self.assertEqual(refused_code(self, fetcher, url), code)
        self.assertEqual(site.requests, [])

    def test_internal_addresses_written_as_numbers_are_refused(self) -> None:
        site = Site()
        fetcher = site.fetcher()
        for host in ("127.0.0.1", "10.1.2.3", "169.254.169.254", "[::1]", "[fe80::1]", "192.168.0.1", "0.0.0.0", "[::ffff:10.0.0.1]"):
            with self.subTest(host=host):
                self.assertEqual(refused_code(self, fetcher, f"http://{host}/latest/meta-data/"), "PRIVATE_ADDRESS")
        self.assertEqual(site.requests, [])

    def test_a_name_that_resolves_to_an_internal_address_is_refused(self) -> None:
        site = Site()
        table = {"evil.example": ["10.0.0.5"], "mixed.example": [PUBLIC, "192.168.1.5"], "v6.example": ["::1"], "empty.example": []}
        fetcher = site.fetcher(resolver=resolver(table))
        for host in table:
            with self.subTest(host=host):
                self.assertEqual(refused_code(self, fetcher, f"https://{host}/"), "PRIVATE_ADDRESS")
        self.assertEqual(site.requests, [])

    def test_the_real_resolver_refuses_the_ways_of_writing_localhost(self) -> None:
        site = Site()
        fetcher = site.fetcher(resolver=resolve_addresses)
        for host in ("localhost", "127.1", "2130706433", "0x7f000001"):
            with self.subTest(host=host):
                with self.assertRaises(FetchRefused) as raised:
                    fetcher.fetch(f"http://{host}/")
                self.assertIn(raised.exception.code, ("PRIVATE_ADDRESS", "DNS"))
        self.assertEqual(site.requests, [])

    def test_a_name_that_does_not_exist_is_unavailable_not_a_crash(self) -> None:
        with self.assertRaises(FetchRefused) as raised:
            Site().fetcher().fetch("https://nothing.example/")
        self.assertEqual((raised.exception.code, raised.exception.outcome), ("DNS", QueryOutcome.UNAVAILABLE))


class ConnectionTests(SimpleTestCase):
    def test_the_connection_goes_to_the_checked_address_with_the_name_kept_for_the_site_and_the_certificate(self) -> None:
        site = Site()
        site.fetcher().fetch("https://example.com/")
        request = site.page_requests()[0]
        self.assertEqual(request.url.host, PUBLIC)  # not the name: it cannot be re-pointed after the check
        self.assertEqual(request.headers["host"], "example.com")
        self.assertEqual(request.extensions["sni_hostname"], "example.com")

    def test_a_second_address_is_tried_when_the_first_does_not_connect(self) -> None:
        calls = []

        def handler(request):
            calls.append(request.url.host)
            if request.url.host == "93.184.216.34":
                raise httpx.ConnectError("down")
            return httpx.Response(200, headers={"content-type": "text/html"}, content=HTML) if request.url.path != "/robots.txt" else httpx.Response(404)

        fetcher = WebsiteFetcher(user_agent="TradePilotResearch/1.0", timeout=5, max_bytes=50_000,
                                 resolver=resolver({"example.com": [PUBLIC, "93.184.216.35"]}), transport=httpx.MockTransport(handler))
        self.assertEqual(fetcher.fetch("https://example.com/").title, "Park Life Designs | Home")
        self.assertIn("93.184.216.35", calls)

    def test_a_timeout_and_an_unreachable_site_are_unavailable(self) -> None:
        for error, code in ((httpx.ReadTimeout("slow"), "TIMEOUT"), (httpx.ConnectError("down"), "CONNECT")):
            with self.subTest(code=code):
                def handler(request, error=error):
                    raise error
                fetcher = WebsiteFetcher(user_agent="x/1", timeout=5, max_bytes=50_000, resolver=resolver(), transport=httpx.MockTransport(handler))
                with self.assertRaises(FetchRefused) as raised:
                    fetcher.fetch("https://example.com/")
                self.assertEqual((raised.exception.code, raised.exception.outcome), (code, QueryOutcome.UNAVAILABLE))

    def test_no_cookies_or_credentials_are_sent_and_the_agent_is_named(self) -> None:
        pages = {"/": (200, {"content-type": "text/html", "set-cookie": "session=abc"}, HTML), "/about-us": (200, {"content-type": "text/html"}, HTML)}
        site = Site(pages)
        fetcher = site.fetcher()
        fetcher.fetch("https://example.com/")
        fetcher.fetch("https://example.com/about-us")
        for request in site.requests:
            self.assertNotIn("cookie", request.headers)
            self.assertNotIn("authorization", request.headers)
            self.assertEqual(request.headers["user-agent"], "TradePilotResearch/1.0")
        self.assertEqual(site.requests[0].headers["accept-encoding"], "identity")


class ClientSettingsTests(SimpleTestCase):
    def test_every_request_is_made_without_proxies_redirect_following_or_a_shared_session(self) -> None:
        from unittest import mock

        site = Site()
        with mock.patch("tradepilot_apps.research.providers.website.httpx.Client", wraps=httpx.Client) as client:
            site.fetcher().fetch("https://example.com/")
        self.assertGreaterEqual(client.call_count, 2)  # robots.txt and the page, each in a fresh client (no cookie jar is kept)
        for call in client.call_args_list:
            self.assertIs(call.kwargs["trust_env"], False)  # never a proxy named in the environment
            self.assertIs(call.kwargs["follow_redirects"], False)  # redirects are followed by our own, checked loop
            self.assertEqual(call.kwargs["timeout"], 5)


class RedirectTests(SimpleTestCase):
    def redirecting(self, location: str, table=None):
        pages = {"/": (302, {"location": location}, b""), "/landing": (200, {"content-type": "text/html"}, HTML)}
        site = Site(pages)
        return site, site.fetcher(resolver=resolver(table))

    def test_a_redirect_to_the_same_site_is_followed(self) -> None:
        site, fetcher = self.redirecting("/landing")
        page = fetcher.fetch("https://example.com/")
        self.assertEqual(page.url, "https://example.com/landing")

    def test_a_redirect_to_an_internal_address_or_scheme_is_refused_at_that_hop(self) -> None:
        for location, code in (("http://169.254.169.254/latest/", "PRIVATE_ADDRESS"), ("http://127.0.0.1:80/", "PRIVATE_ADDRESS"),
                               ("file:///etc/passwd", "BAD_URL"), ("http://example.com:22/", "BAD_PORT"), ("http://internal.example/", "PRIVATE_ADDRESS")):
            with self.subTest(location=location):
                site, fetcher = self.redirecting(location, {"internal.example": ["10.0.0.9"]})
                self.assertEqual(refused_code(self, fetcher, "https://example.com/"), code)
                self.assertTrue(all(r.url.host == PUBLIC for r in site.requests))  # nothing else was ever contacted

    def test_a_redirect_loop_stops(self) -> None:
        site = Site({"/": (302, {"location": "/"}, b"")})
        self.assertEqual(refused_code(self, site.fetcher(), "https://example.com/"), "TOO_MANY_REDIRECTS")
        self.assertEqual(len(site.page_requests()), 4)  # the first request and three redirects


class RobotsTests(SimpleTestCase):
    def test_a_disallowed_page_is_never_requested(self) -> None:
        site = Site(robots=(200, "User-agent: *\nDisallow: /"))
        self.assertEqual(refused_code(self, site.fetcher(), "https://example.com/"), "ROBOTS")
        self.assertEqual(site.page_requests(), [])

    def test_rules_for_our_own_name_apply(self) -> None:
        site = Site(robots=(200, "User-agent: TradePilotResearch\nDisallow: /\n\nUser-agent: *\nAllow: /"))
        self.assertEqual(refused_code(self, site.fetcher(), "https://example.com/"), "ROBOTS")

    def test_a_partial_disallow_blocks_only_that_path(self) -> None:
        site = Site({"/": (200, {"content-type": "text/html"}, HTML), "/private/x": (200, {"content-type": "text/html"}, HTML)},
                    robots=(200, "User-agent: *\nDisallow: /private"))
        fetcher = site.fetcher()
        self.assertEqual(fetcher.fetch("https://example.com/").host, "example.com")
        self.assertEqual(refused_code(self, fetcher, "https://example.com/private/x"), "ROBOTS")

    def test_no_robots_file_allows_and_a_failing_site_is_not_read(self) -> None:
        self.assertEqual(Site(robots=None).fetcher().fetch("https://example.com/").title, "Park Life Designs | Home")
        self.assertEqual(Site(robots=(403, "")).fetcher().fetch("https://example.com/").title, "Park Life Designs | Home")
        failing = Site(robots=(503, ""))
        self.assertEqual(refused_code(self, failing.fetcher(), "https://example.com/"), "HTTP_5XX")
        self.assertEqual(failing.page_requests(), [])  # robots.txt could not be checked, so the page was not requested

    def test_robots_is_read_once_per_site(self) -> None:
        pages = {"/": (200, {"content-type": "text/html"}, HTML), "/about-us": (200, {"content-type": "text/html"}, HTML)}
        site = Site(pages, robots=(200, "User-agent: *\nAllow: /"))
        fetcher = site.fetcher()
        fetcher.fetch("https://example.com/")
        fetcher.fetch("https://example.com/about-us")
        self.assertEqual(len([r for r in site.requests if r.url.path == "/robots.txt"]), 1)

    def test_robots_itself_cannot_be_used_to_reach_an_internal_address(self) -> None:
        site = Site()
        site.robots = (301, "")
        original = site.__call__

        def handler(request):
            if request.url.path == "/robots.txt":
                site.requests.append(request)
                return httpx.Response(302, headers={"location": "http://169.254.169.254/robots.txt"})
            return original(request)

        fetcher = WebsiteFetcher(user_agent="TradePilotResearch/1.0", timeout=5, max_bytes=50_000, resolver=resolver(), transport=httpx.MockTransport(handler))
        self.assertEqual(refused_code(self, fetcher, "https://example.com/"), "ROBOTS")
        self.assertTrue(all(r.url.host == PUBLIC for r in site.requests))


class LimitsAndTypesTests(SimpleTestCase):
    def test_a_page_over_the_size_limit_is_refused_and_reading_stops_early(self) -> None:
        read = []

        class Chunks(httpx.SyncByteStream):
            def __iter__(self):
                for number in range(1000):
                    read.append(number)
                    yield b"x" * 1000

        def handler(request):
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(200, headers={"content-type": "text/html"}, stream=Chunks())

        fetcher = WebsiteFetcher(user_agent="x/1", timeout=5, max_bytes=10_000, resolver=resolver(), transport=httpx.MockTransport(handler))
        self.assertEqual(refused_code(self, fetcher, "https://example.com/"), "TOO_BIG")
        self.assertLess(len(read), 50)  # it did not download the whole stream

    def test_only_text_pages_are_read(self) -> None:
        for content_type in ("application/pdf", "image/png", "application/octet-stream", "application/json", ""):
            with self.subTest(content_type=content_type):
                site = Site({"/": (200, {"content-type": content_type}, b"%PDF-1.4 binary")})
                self.assertEqual(refused_code(self, site.fetcher(), "https://example.com/"), "NOT_TEXT")

    def test_statuses_map_to_outcomes(self) -> None:
        for status, code, outcome in ((404, "HTTP_404", QueryOutcome.NO_MATCH), (410, "HTTP_404", QueryOutcome.NO_MATCH),
                                      (403, "HTTP_4XX", QueryOutcome.RESTRICTED), (500, "HTTP_5XX", QueryOutcome.UNAVAILABLE),
                                      (503, "HTTP_5XX", QueryOutcome.UNAVAILABLE)):
            with self.subTest(status=status):
                site = Site({"/": (status, {"content-type": "text/html"}, b"")})
                with self.assertRaises(FetchRefused) as raised:
                    site.fetcher().fetch("https://example.com/")
                self.assertEqual((raised.exception.code, raised.exception.outcome), (code, outcome))


class ReadingTests(SimpleTestCase):
    def test_title_headings_visible_text_and_links_are_taken_and_scripts_are_not(self) -> None:
        page = Site().fetcher().fetch("https://example.com/")
        self.assertEqual((page.title, page.headings), ("Park Life Designs | Home", ("Park Life Designs",)))
        self.assertIn("We supply wall art to retailers.", page.text)
        self.assertIn("Wall art and planters", page.text)  # the description in the page head
        for hidden in ("SCRIPT-TEXT", "NOSCRIPT-TEXT", "color:red"):
            self.assertNotIn(hidden, page.text)
        self.assertEqual(len(page.content_hash), 64)
        self.assertEqual(page.url, "https://example.com/")

    def test_the_text_is_cut_to_a_fixed_size(self) -> None:
        body = "<html><body>" + "<p>word </p>" * 10_000 + "</body></html>"
        page = Site({"/": (200, {"content-type": "text/html"}, body)}).fetcher(max_bytes=500_000).fetch("https://example.com/")
        self.assertLessEqual(len(page.text), 12_000)

    def test_plain_text_and_a_declared_charset_are_read(self) -> None:
        text = Site({"/": (200, {"content-type": "text/plain"}, "Cafe Ltd.")}).fetcher().fetch("https://example.com/")
        self.assertEqual(text.text, "Cafe Ltd.")
        latin = Site({"/": (200, {"content-type": "text/html; charset=iso-8859-1"}, "<html><body><p>Caf\xe9 Ltd</p></body></html>".encode("latin-1"))})
        self.assertIn("Café Ltd", latin.fetcher().fetch("https://example.com/").text)

    def test_broken_html_does_not_crash(self) -> None:
        page = Site({"/": (200, {"content-type": "text/html"}, "<html><body><p>Unclosed <b>bold <a href='/x'>link")}).fetcher().fetch("https://example.com/")
        self.assertIn("Unclosed bold link", page.text)

    def test_the_pages_worth_reading_next_are_on_the_same_site_and_look_useful(self) -> None:
        page = Site().fetcher().fetch("https://example.com/")
        self.assertEqual(pick_pages(page), ["https://example.com/about-us", "https://example.com/shop/products"])
        self.assertEqual(pick_pages(page, limit=1), ["https://example.com/about-us"])


class ReaderLogTests(TestCase):
    def test_every_page_is_logged_with_its_outcome_and_size_but_no_address_or_text(self) -> None:
        reader = WebsiteReader(Site({"/": (200, {"content-type": "text/html"}, HTML)}).fetcher())
        ok = reader.read("https://example.com/")
        refused = reader.read("http://10.0.0.1/secret-path")
        self.assertIsNotNone(ok.page)
        self.assertEqual(refused.refusal.code, "PRIVATE_ADDRESS")
        rows = list(ProviderCallLog.objects.order_by("call_id"))
        self.assertEqual([(r.provider_code, r.outcome) for r in rows], [("WEBSITE_FETCH", "FOUND"), ("WEBSITE_FETCH", "RESTRICTED")])
        self.assertIn("reason=PRIVATE_ADDRESS", rows[1].request_summary)
        for row in rows:
            for private in ("example.com", "10.0.0.1", "secret-path", "Park Life", "SCRIPT-TEXT"):
                self.assertNotIn(private, row.request_summary + row.endpoint_name)
