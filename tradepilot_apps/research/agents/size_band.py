"""Employee numbers as a size band. Sources rarely agree on an exact headcount (Apollo 3,412, a news article "about 3,500"),
but they agree on a band, so the band is what can reach VERIFIED from two kinds of source. A band is given only when the
whole answer fits inside one band; anything vague or crossing two bands gives None (the words stay in the text field)."""

import re

F_EMPLOYEE_BAND = "company.employee_band"
BANDS = ((1, 10, "1-10"), (11, 50, "11-50"), (51, 200, "51-200"), (201, 500, "201-500"), (501, 1000, "501-1000"),
         (1001, 5000, "1001-5000"), (5001, 10000, "5001-10000"), (10001, None, "10001+"))
_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|m|million)?(?![\w])")
_MORE = re.compile(r"\+|\b(over|more than|above|exceeds?|in excess of)\b")
_FEWER = re.compile(r"\b(under|fewer than|less than|below|up to)\b")
_SCALE = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000}


def band_of(count: int) -> str | None:
    for low, high, name in BANDS:
        if count >= low and (high is None or count <= high):
            return name
    return None


def employee_band(value) -> str | None:
    """'~3,000 to 4,000' -> '1001-5000'; 166000 -> '10001+'; '40-80' -> None (two bands); 'a few hundred' -> None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return band_of(value)
    text = str(value or "").lower()  # dashes need no care: only the numbers are read
    numbers = []
    for digits, scale in _NUMBER.findall(text):
        try:
            number = float(digits.replace(",", "")) * _SCALE.get(scale, 1)
        except ValueError:
            return None
        numbers.append(int(number))
    if len(numbers) > 1:  # a year next to a headcount ('3,000 employees in 2024') is not a headcount
        numbers = [n for n in numbers if not 1900 <= n <= 2100] or numbers
    if not numbers or len(numbers) > 2:
        return None
    low, high = min(numbers), max(numbers)
    if _MORE.search(text):
        if len(numbers) != 1:
            return None
        floor = low + 1 if re.search(r"\b(over|more than|above|exceeds?|in excess of)\b", text) else low
        return "10001+" if floor >= 10001 else None
    if _FEWER.search(text):
        return "1-10" if len(numbers) == 1 and 1 <= high <= 10 else None
    first, last = band_of(low), band_of(high)
    return first if first is not None and first == last else None
