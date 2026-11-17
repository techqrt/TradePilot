"""What a provider call cost, worked out from the tokens and searches it used. Money is held as whole micro-dollars
(1 dollar = 1,000,000) so sums are exact. These are estimates at list price: they ignore free allowances, volume discounts
and rounding by the provider. The invoice is the truth; this tells which prompt is expensive."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from tradepilot.config import configurations

MICROS_PER_DOLLAR = 1_000_000


@dataclass(frozen=True)
class Prices:
    input_per_million: Decimal
    output_per_million: Decimal
    per_thousand_searches: Decimal


# US dollars, paid tier, read from Google's price page on 2026-11-02. Change them in the environment, not here, when they move.
KNOWN_PRICES = {
    "gemini-3.5-flash-lite": Prices(Decimal("0.30"), Decimal("2.50"), Decimal("14")),
    "gemini-3.1-flash-lite": Prices(Decimal("0.25"), Decimal("1.50"), Decimal("14")),
}


def prices_for(model: str) -> Prices | None:
    """The prices set in the environment win; else the built-in list for known models; else None (price unknown)."""
    if configurations.gemini_price_input_per_million is not None:
        return Prices(
            configurations.gemini_price_input_per_million, configurations.gemini_price_output_per_million,
            configurations.gemini_price_per_thousand_searches,
        )
    return KNOWN_PRICES.get(model)


def cost_micros(model: str, tokens_in: int | None, tokens_out: int | None, searches: int = 0) -> tuple[int, bool]:
    """(cost in micro-dollars, whether the model's price is known). An unknown price gives (0, False): never a made-up number."""
    prices = prices_for(model)
    if prices is None:
        return 0, False
    # tokens x (dollars per million tokens) is already in micro-dollars; searches x (dollars per 1000) x 1000 likewise.
    micros = (
        Decimal(tokens_in or 0) * prices.input_per_million
        + Decimal(tokens_out or 0) * prices.output_per_million
        + Decimal(searches) * prices.per_thousand_searches * 1000
    )
    return int(micros.quantize(Decimal(1), rounding=ROUND_HALF_UP)), True


def dollars(micros: int) -> str:
    """'$0.001100' for 1100 micro-dollars. Six decimals is exact (a micro-dollar is the unit), and one call costs a fraction of a cent."""
    return f"${Decimal(micros) / MICROS_PER_DOLLAR:.6f}"
