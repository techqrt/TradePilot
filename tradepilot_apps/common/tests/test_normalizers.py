from django.test import SimpleTestCase

from tradepilot_apps.common.normalizers import (
    blank_to_none,
    is_valid_domain,
    normalize_country_code,
    normalize_domain,
    normalize_email,
    normalize_handle,
    normalize_name,
)


class NormalizerTests(SimpleTestCase):
    def test_domain_loses_scheme_credentials_port_path_query_www_and_case(self) -> None:
        cases = {
            "https://WWW.Example.COM/about?x=1#top": "example.com",
            "http://user:secret@shop.example.co.uk:8080/a/b": "shop.example.co.uk",
            "Example.com.": "example.com",
            "  example.com  ": "example.com",
            "www.example.com": "example.com",
            "example.com/path": "example.com",
            "": "",
            None: "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_domain(raw), expected)

    def test_domain_validity(self) -> None:
        for good in ("example.com", "shop.example.co.uk", "xn--bcher-kva.example"):
            self.assertTrue(is_valid_domain(good), good)
        for bad in ("", "example", "not a domain", "-bad.com", "bad-.com", "a..com", "exa mple.com", "example.c"):
            self.assertFalse(is_valid_domain(bad), bad)

    def test_name_is_lowercase_accent_free_and_punctuation_collapsed(self) -> None:
        self.assertEqual(normalize_name("  Café  Müller, Inc. "), "cafe muller inc")
        self.assertEqual(normalize_name("Park-Life   Designs!"), "park life designs")
        self.assertEqual(normalize_name("!!!"), "")
        self.assertEqual(normalize_name(None), "")

    def test_legal_suffixes_are_kept(self) -> None:
        self.assertNotEqual(normalize_name("Acme Inc"), normalize_name("Acme"))

    def test_email_handle_country_and_blank(self) -> None:
        self.assertEqual(normalize_email("  A.B@Example.COM "), "a.b@example.com")
        self.assertEqual(normalize_handle(" @Example_Co "), "example_co")
        self.assertEqual(normalize_country_code(" in "), "IN")
        self.assertIsNone(blank_to_none("   "))
        self.assertIsNone(blank_to_none(None))
        self.assertEqual(blank_to_none("  x "), "x")
