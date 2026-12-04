"""Executable prices from the live public book (M03). Nothing here is stored or placed.

The public book shows only the top 10 levels of each side, so a fill is priced against what is
visible and flagged ``insufficient_depth`` when that is not enough. Taker fees follow
docs.polymarket.com/trading/fees: ``fee = shares × rate × (p × (1 − p)) ** exponent`` in USDC,
per fill level.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from polyberg.research.models import BookLevel

VISIBLE_DEPTH = 10
DEPTH_NOTE = (
    f"Only the top {VISIBLE_DEPTH} levels of each side of the public book are visible; deeper "
    "liquidity is not counted."
)
_EPS = 1e-9


@dataclass(frozen=True)
class FeeTerms:
    rate: float = 0.0
    exponent: float = 1.0
    source: str = "assumed 0%"

    def per_share(self, price: float) -> float:
        if self.rate <= 0:
            return 0.0
        return self.rate * (price * (1 - price)) ** self.exponent

    def exact_per_share(self, price: float) -> Fraction:
        """``per_share`` in exact rational arithmetic on the printed decimals.

        Exact for whole-number exponents (the documented case); any other exponent goes
        through the float result.
        """
        if self.rate <= 0:
            return Fraction(0)
        if float(self.exponent).is_integer():
            p = _exact(price)
            return _exact(self.rate) * (p * (1 - p)) ** int(self.exponent)
        return _exact(self.per_share(price))


def _exact(value: float) -> Fraction:
    return Fraction(repr(float(value)))


@dataclass(frozen=True)
class Fill:
    """A walk of one side of the book.

    ``notional`` is Σ size × price over the levels used, before fees. A buyer pays
    ``notional + fees``; a seller receives ``notional − fees``.
    """

    requested: float | None  # shares asked for (None for a budget walk)
    shares: float  # shares the visible levels fill
    notional: float
    fees: float
    levels_used: int
    insufficient_depth: bool
    # The same walk in exact rational arithmetic on the printed decimals, so a fill that
    # exactly breaks even is never classified from float dust.
    exact_shares: Fraction = Fraction(0)
    exact_notional: Fraction = Fraction(0)
    exact_fees: Fraction = Fraction(0)

    @property
    def average_price(self) -> float | None:
        return self.notional / self.shares if self.shares > _EPS else None

    @property
    def cost(self) -> float:
        return self.notional + self.fees

    @property
    def proceeds(self) -> float:
        return self.notional - self.fees


def vwap_for_shares(
    levels: Sequence[BookLevel], shares: float, fee: FeeTerms | None = None
) -> Fill:
    """Fill ``shares`` against ``levels`` (best first). ``average_price`` is the VWAP."""
    if not shares >= 0:
        raise ValueError("shares must be ≥ 0")
    fee = fee or FeeTerms()
    remaining, filled, notional, fees, used = shares, 0.0, 0.0, 0.0, 0
    exact = [Fraction(0)] * 3
    for level in levels:
        if remaining <= _EPS:
            break
        take = min(level.size, remaining)
        if take <= 0:
            continue
        filled += take
        notional += take * level.price
        fees += take * fee.per_share(level.price)
        _add_exact(exact, take, level.price, fee)
        remaining -= take
        used += 1
    return Fill(shares, filled, notional, fees, used, remaining > _EPS, *exact)


def _add_exact(exact: list[Fraction], take: float, price: float, fee: FeeTerms) -> None:
    q = _exact(take)
    exact[0] += q
    exact[1] += q * _exact(price)
    exact[2] += q * fee.exact_per_share(price)


def shares_for_budget(
    levels: Sequence[BookLevel], budget: float, fee: FeeTerms | None = None
) -> Fill:
    """Buy as many shares as ``budget`` (fees included) affords from ``levels`` (asks)."""
    if not budget >= 0:
        raise ValueError("budget must be ≥ 0")
    fee = fee or FeeTerms()
    remaining, filled, notional, fees, used = budget, 0.0, 0.0, 0.0, 0
    exact = [Fraction(0)] * 3
    exhausted = True
    for level in levels:
        unit = level.price + fee.per_share(level.price)
        if remaining <= _EPS:
            exhausted = False
            break
        if unit <= 0 or level.size <= 0:
            continue
        take = min(level.size, remaining / unit)
        filled += take
        notional += take * level.price
        fees += take * fee.per_share(level.price)
        _add_exact(exact, take, level.price, fee)
        remaining -= take * unit
        used += 1
        if take < level.size:
            exhausted = False
            break
    # The visible book ran out with budget left over.
    insufficient = exhausted and remaining > _EPS
    return Fill(None, filled, notional, fees, used, insufficient, *exact)


def visible_shares(levels: Sequence[BookLevel]) -> float:
    return sum(level.size for level in levels)
