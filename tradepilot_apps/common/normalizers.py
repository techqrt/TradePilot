"""Pure string clean-ups shared by every app. They never raise: validation is a separate step."""
import re
import unicodedata

_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_NOT_ALPHANUMERIC = re.compile(r"[^a-z0-9]+")


def normalize_email(email: str | None) -> str:
    """Trimmed and lowercase, so one address is one account."""
    return (email or "").strip().lower()


def normalize_domain(value: str | None) -> str:
    """`https://WWW.Example.com:8080/path?x=1` becomes `example.com`.

    Lowercase, no scheme, credentials, port, path, query or trailing dot. A leading `www.` is dropped
    because it is the same site for identity purposes.
    """
    text = _SCHEME.sub("", (value or "").strip().lower())
    host = re.split(r"[/?#]", text, maxsplit=1)[0]
    host = host.rsplit("@", 1)[-1].split(":", 1)[0].strip(".")
    return host[4:] if host.startswith("www.") else host


def is_valid_domain(domain: str) -> bool:
    return bool(_HOSTNAME.match(domain))


def normalize_name(value: str | None) -> str:
    """Searchable form of a company name: accents removed, lowercase, punctuation collapsed to single spaces.
    Legal suffixes are kept; deciding that "Acme Inc" and "Acme" are one company is entity resolution's job."""
    decomposed = unicodedata.normalize("NFKD", value or "")
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _NOT_ALPHANUMERIC.sub(" ", plain.lower()).strip()


def normalize_handle(value: str | None) -> str:
    return (value or "").strip().lower().lstrip("@")


def normalize_country_code(value: str | None) -> str:
    return (value or "").strip().upper()


def blank_to_none(value: str | None) -> str | None:
    """Optional text columns store NULL, never an empty string, so "unknown" has one representation."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None
