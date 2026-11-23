"""Country names as a page writes them, to ISO 3166-1 alpha-2 codes. Only countries that matter for sourcing and selling
are listed; a name that is not here is not guessed (the answer is dropped and stays a gap)."""

_NAMES = {
    "US": ("united states", "united states of america", "usa", "u.s.a.", "u.s.", "us"), "CA": ("canada",),
    "MX": ("mexico",), "GB": ("united kingdom", "uk", "u.k.", "great britain", "britain", "england", "scotland", "wales"),
    "IE": ("ireland",), "FR": ("france",), "DE": ("germany",), "IT": ("italy",), "ES": ("spain",), "PT": ("portugal",),
    "NL": ("netherlands", "the netherlands", "holland"), "BE": ("belgium",), "CH": ("switzerland",), "AT": ("austria",),
    "SE": ("sweden",), "NO": ("norway",), "DK": ("denmark",), "FI": ("finland",), "PL": ("poland",), "CZ": ("czech republic", "czechia"),
    "HU": ("hungary",), "RO": ("romania",), "BG": ("bulgaria",), "GR": ("greece",), "TR": ("turkey", "türkiye", "turkiye"),
    "CN": ("china", "prc", "people's republic of china"), "HK": ("hong kong",), "TW": ("taiwan",), "JP": ("japan",),
    "KR": ("south korea", "korea", "republic of korea"), "IN": ("india",), "PK": ("pakistan",), "BD": ("bangladesh",),
    "LK": ("sri lanka",), "NP": ("nepal",), "VN": ("vietnam", "viet nam"), "TH": ("thailand",), "MY": ("malaysia",),
    "ID": ("indonesia",), "PH": ("philippines",), "SG": ("singapore",), "KH": ("cambodia",), "MM": ("myanmar", "burma"),
    "AU": ("australia",), "NZ": ("new zealand",), "BR": ("brazil",), "AR": ("argentina",), "CL": ("chile",), "CO": ("colombia",),
    "PE": ("peru",), "EG": ("egypt",), "MA": ("morocco",), "ZA": ("south africa",), "KE": ("kenya",), "NG": ("nigeria",),
    "AE": ("united arab emirates", "uae", "u.a.e."), "SA": ("saudi arabia",), "IL": ("israel",), "JO": ("jordan",),
    "UA": ("ukraine",), "RU": ("russia",),
}
COUNTRY_CODES = {name: code for code, names in _NAMES.items() for name in names}


def country_code(name: str) -> str | None:
    """'Made in China' style names to a code: 'China' -> 'CN'. Unknown names give None."""
    return COUNTRY_CODES.get(" ".join(name.casefold().replace(".", ".").split()).strip(" ,;"))
