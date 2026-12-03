"""Checks on what a page or a search said before it becomes a fact. Each rule comes from a bad value a real run stored (Apple Inc.,
2026-12-03). They only reject or tidy: nothing is invented, and a rejected value leaves the field to another source or an open gap."""

import re

# A button or menu line, not a statement about the company ("Find an Apple Store or other retailer near you").
IMPERATIVES = {"find", "shop", "buy", "discover", "explore", "see", "get", "visit", "browse", "view", "learn", "sign", "join", "check",
               "order", "read", "contact", "subscribe", "download", "compare", "start", "try", "click", "choose", "add"}
# The word that follows in a button line. Without it, 'Contact lenses' or 'Order management software' would be thrown away.
ADDRESSED_TO_READER = {"a", "an", "the", "our", "your", "all", "now", "more", "us", "everything", "online", "today", "about", "here", "this", "these"}
CALL_PHRASES = ("near you", "click here", "your cart", "your bag", "sign up", "log in")
BARE_ANSWERS = {"true", "false", "yes", "no", "possibly", "likely", "unlikely", "maybe"}
# Sites where anyone can post or upload: never the evidence for a company fact (facts were cited from reddit.com and scribd.com).
USER_GENERATED = ("reddit.com", "quora.com", "scribd.com", "slideshare.net", "studocu.com", "coursehero.com", "brainly.com",
                  "answers.com", "pinterest.com", "fandom.com")
_EXAMPLES = re.compile(r"\s*\((?:such as|including|includes|e\.g\.?|eg|like|for example)\b[^()]*\)", re.IGNORECASE)
_LEADING = re.compile(r"^(?:and|or|&)\s+", re.IGNORECASE)
_EMPTY_ITEMS = {"etc", "and more", "more", "others", "other", "and others"}


def is_call_to_action(value: str) -> bool:
    lowered = " ".join(value.casefold().split())
    words = re.findall(r"[a-z]+", lowered)
    if lowered.endswith("?") or any(phrase in lowered for phrase in CALL_PHRASES):
        return True
    return len(words) > 1 and words[0] in IMPERATIVES and words[1] in ADDRESSED_TO_READER


def is_bare_answer(value: str) -> bool:
    """'True' or 'Yes' says nothing a person can read or check."""
    return value.casefold().strip(" .!") in BARE_ANSWERS


def single_category(value: str) -> str | None:
    """One kind of thing, not a list of several ('iPhone, iPad, Apple Watch, Mac, and Apple TV' is a list)."""
    return None if value.count(",") >= 2 or ";" in value else value


def tidy_item(value: str) -> str | None:
    """One list item without a leading 'and'; None for an empty tail or a piece with an unmatched bracket."""
    item = _LEADING.sub("", value.strip()).strip(" .")
    if not item or item.casefold() in _EMPTY_ITEMS or item.count("(") != item.count(")"):
        return None
    return item


def split_items(text: str) -> list[str]:
    """A comma or semicolon list. Bracketed examples ('(such as A, B)') are removed, and a comma inside other brackets does not split."""
    text = _EXAMPLES.sub("", text)
    parts, depth, current = [], 0, ""
    for char in text:
        depth = depth + 1 if char == "(" else max(depth - 1, 0) if char == ")" else depth
        if char in ",;" and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [item for item in (tidy_item(part) for part in parts) if item]


def is_user_generated(domain: str) -> bool:
    host = (domain or "").casefold().removeprefix("www.")
    return any(host == site or host.endswith("." + site) for site in USER_GENERATED)
