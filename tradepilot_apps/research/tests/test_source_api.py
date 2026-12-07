import logging
from dataclasses import replace
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from tradepilot.config import Secret, configurations
from tradepilot_apps.companies.tests.api_base import CompaniesApiTestCase
from tradepilot_apps.research.models import ProviderCallLog, ProviderConfig
from tradepilot_apps.research.services import sources as module

KEY = "sk-test-secret-key-value-123456"
EXPECTED_ORDER = ["LLM_WEB_SEARCH", "WEBSITE_FETCH", "GLEIF", "APOLLO", "UN_COMTRADE", "TRADE_DATA", "GOVERNMENT_REGISTRIES", "LINKEDIN",
                  "B2B_DIRECTORIES_TRADE_FAIRS", "RETAILER_SITES", "NEWS_SOCIAL_OSINT"]


class SourceApiTestCase(CompaniesApiTestCase):
    def configure(self, **changes) -> None:
        values = replace(configurations, gemini_api_key=Secret(""), gemini_model="", apollo_api_key=Secret(""), gleif_base_url="", **changes)
        patcher = mock.patch.object(module, "configurations", values)
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self, **params) -> dict:
        response = self.get("research-source-get-all", limit=100, **params)
        self.assertEqual(response.status_code, 200, response.content)
        return {row["sourceKey"]: row for row in response.json()["data"]["data"]}

    def call(self, code: str, age_days: int = 0) -> None:
        row = ProviderCallLog.objects.create(provider_code=code, endpoint_name="x", outcome="FOUND", duration_ms=1)
        ProviderCallLog.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=age_days))


class StateTests(SourceApiTestCase):
    def test_every_source_is_listed_in_order_and_anyone_signed_in_may_read(self) -> None:
        self.configure()
        self.assertEqual(list(self.rows()), EXPECTED_ORDER)
        self.sign_out()
        self.assertEqual(self.get("research-source-get-all").status_code, 401)

    def test_sources_with_no_adapter_say_so_and_have_nothing_else(self) -> None:
        self.configure()
        row = self.rows()["UN_COMTRADE"]
        self.assertEqual((row["state"], row["providerCode"], row["isEnabled"], row["accessVerified"], row["callsLast30Days"], row["lastCallAt"]),
                         ("NO_ADAPTER", None, None, None, None, None))

    def test_a_source_the_server_cannot_reach_needs_setup_even_when_switched_on(self) -> None:
        self.configure()
        for code in ("LLM_WEB_SEARCH", "GLEIF", "APOLLO"):
            ProviderConfig.objects.create(provider_code=code, is_enabled=True)
        rows = self.rows()
        self.assertEqual([rows[code]["state"] for code in ("LLM_WEB_SEARCH", "GLEIF", "APOLLO")], ["NEEDS_SETUP"] * 3)

    def test_set_up_but_switched_off_is_disabled_and_switched_on_is_available(self) -> None:
        self.configure()
        values = replace(module.configurations, gemini_api_key=Secret(KEY), gemini_model="m", apollo_api_key=Secret(KEY),
                         gleif_base_url="https://gleif.example/api/v1")
        with mock.patch.object(module, "configurations", values):
            states = lambda: [self.rows()[code]["state"] for code in ("LLM_WEB_SEARCH", "GLEIF", "APOLLO")]
            self.assertEqual(states(), ["DISABLED"] * 3)
            for code in ("LLM_WEB_SEARCH", "GLEIF", "APOLLO"):
                ProviderConfig.objects.create(provider_code=code, is_enabled=True)
            self.assertEqual(states(), ["AVAILABLE"] * 3)

    def test_the_model_name_and_an_https_address_are_both_needed(self) -> None:
        self.configure()
        base = module.configurations
        for changes, code in (({"gemini_api_key": Secret(KEY)}, "LLM_WEB_SEARCH"), ({"gemini_model": "m"}, "LLM_WEB_SEARCH"),
                              ({"gleif_base_url": "http://gleif.example"}, "GLEIF")):
            ProviderConfig.objects.get_or_create(provider_code=code, defaults={"is_enabled": True})
            with mock.patch.object(module, "configurations", replace(base, **changes)):
                self.assertEqual(self.rows()[code]["state"], "NEEDS_SETUP", changes)

    def test_the_website_reader_has_no_switch_and_no_verification(self) -> None:
        self.configure()
        row = self.rows()["WEBSITE_FETCH"]
        self.assertEqual((row["state"], row["isEnabled"], row["accessVerified"]), ("AVAILABLE", True, None))


class SettingsAndUsageTests(SourceApiTestCase):
    def test_stored_settings_and_usage_are_shown(self) -> None:
        self.configure()
        when = timezone.now()
        ProviderConfig.objects.create(provider_code="GLEIF", is_enabled=True, access_verified=True, access_verified_at=when,
                                      rate_limit_per_minute=50, terms_url="https://gleif.example/terms", license_notes="CC0")
        self.call("GLEIF")
        self.call("GLEIF", age_days=5)
        self.call("GLEIF", age_days=45)
        self.call("APOLLO", age_days=45)
        rows = self.rows()
        row = rows["GLEIF"]
        self.assertEqual((row["accessVerified"], row["rateLimitPerMinute"], row["termsUrl"], row["licenseNotes"], row["callsLast30Days"]),
                         (True, 50, "https://gleif.example/terms", "CC0", 2))
        self.assertIsNotNone(row["lastCallAt"])
        self.assertEqual((rows["APOLLO"]["callsLast30Days"], rows["APOLLO"]["isEnabled"], rows["APOLLO"]["accessVerified"]), (0, False, False))
        self.assertIsNotNone(rows["APOLLO"]["lastCallAt"])  # the last call is shown even when it is old
        self.assertIsNone(rows["LLM_WEB_SEARCH"]["lastCallAt"])

    def test_a_key_never_appears_in_the_answer_or_the_log(self) -> None:
        self.configure()
        values = replace(module.configurations, gemini_api_key=Secret(KEY), apollo_api_key=Secret(KEY), gemini_model="m")
        with mock.patch.object(module, "configurations", values), self.assertLogs(level=logging.DEBUG) as logged:
            response = self.get("research-source-get-all")
        self.assertNotIn(KEY, response.content.decode())
        self.assertNotIn(KEY, "\n".join(logged.output))
        self.assertEqual(sorted(response.json()["data"]["data"][0]), sorted((  # the exact set of fields: nothing else can ride along
            "sourceKey", "name", "description", "state", "providerCode", "isEnabled", "accessVerified", "accessVerifiedAt",
            "rateLimitPerMinute", "termsUrl", "licenseNotes", "callsLast30Days", "lastCallAt")))


class ListRulesTests(SourceApiTestCase):
    def test_filter_search_sort_and_selected_values(self) -> None:
        self.configure()
        self.assertEqual(list(self.rows(state="NO_ADAPTER")), EXPECTED_ORDER[4:])
        self.assertEqual(list(self.rows(state="NEEDS_SETUP")), ["LLM_WEB_SEARCH", "GLEIF", "APOLLO"])
        self.assertEqual(list(self.rows(search_key="trade")), ["LLM_WEB_SEARCH", "UN_COMTRADE", "TRADE_DATA", "B2B_DIRECTORIES_TRADE_FAIRS"])
        names = [row["name"] for row in self.get("research-source-get-all", sort_by="name", sort_order="desc", limit=100).json()["data"]["data"]]
        self.assertEqual(names, sorted(names, key=str.casefold, reverse=True))
        only = self.get("research-source-get-all", values="name,state", limit=2).json()["data"]
        self.assertEqual(([sorted(row) for row in only["data"]], only["totalCount"]), ([["name", "state"]] * 2, 11))

    def test_bad_parameters_are_refused(self) -> None:
        for params in ({"state": "NOPE"}, {"sort_by": "state"}, {"filter_key": "state", "filter_value": "x"}, {"sort_by": "password"}):
            self.assertEqual(self.get("research-source-get-all", **params).status_code, 400, params)
