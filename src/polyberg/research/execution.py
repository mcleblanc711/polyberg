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

    def exact_fee(self, price: float) -> tuple[Fraction, bool]:
        """``per_share`` in exact rational arithmetic on the printed decimals, and whether it
        is exact.

        The power is exact whenever its result is rational: a whole-number exponent, or a
        fractional one whose root of ``p × (1 − p)`` is exact (``0.16 ** 0.5`` is ``0.4``).
        Otherwise the float result is returned and marked approximate.
        """
        if self.rate <= 0:
            return Fraction(0), True
        p = _exact(price)
        power = _rational_power(p * (1 - p), _exact(self.exponent))
        if power is None:
            return _exact(self.per_share(price)), False
        return _exact(self.rate) * power, True


def _exact(value: float) -> Fraction:
    return Fraction(repr(float(value)))


def _root(n: int, k: int) -> int | None:
    """The exact integer k-th root of n ≥ 0, or None (integer Newton iteration)."""
    if n < 2:
        return n
    x = 1 << -(-n.bit_length() // k)  # ≥ the root
    while True:
        y = ((k - 1) * x + n // x ** (k - 1)) // k
        if y >= x:
            break
        x = y
    return x if x**k == n else None


def _rational_power(base: Fraction, exponent: Fraction) -> Fraction | None:
    """``base ** exponent`` when it is rational, else None."""
    if exponent.denominator == 1:
        if base == 0 and exponent < 0:
            return None
        return base**exponent.numerator
    if base < 0 or exponent.denominator > 64:
        return None
    if base == 0:
        return Fraction(0) if exponent > 0 else None
    k = exponent.denominator
    top, bottom = _root(base.numerator, k), _root(base.denominator, k)
    if top is None or bottom is None:
        return None
    return Fraction(top, bottom) ** exponent.numerator


@dataclass(frozen=True)
class Fill:
    """A walk of one side of the book, in exact rational arithmetic on the printed decimals.

    ``notional`` is Σ size × price over the levels used, before fees. A buyer pays
    ``notional + fees``; a seller receives ``notional − fees``. The float fields are the
    exact ones converted once, so a fill that exactly breaks even is never classified from
    float dust. ``fees_approximate`` is set when a fee power has no rational value.
    """

    requested: float | None  # shares asked for (None for a budget walk)
    shares: float  # shares the visible levels fill
    notional: float
    fees: float
    levels_used: int
    insufficient_depth: bool
    exact_shares: Fraction = Fraction(0)
    exact_notional: Fraction = Fraction(0)
    exact_fees: Fraction = Fraction(0)
    fees_approximate: bool = False

    @property
    def average_price(self) -> float | None:
        return self.notional / self.shares if self.shares > _EPS else None

    @property
    def cost(self) -> float:
        return float(self.exact_notional + self.exact_fees)

    @property
    def proceeds(self) -> float:
        return float(self.exact_notional - self.exact_fees)


def _fill(requested, shares, notional, fees, used, short, approximate) -> Fill:
    return Fill(
        requested=requested,
        shares=float(shares),
        notional=float(notional),
        fees=float(fees),
        levels_used=used,
        insufficient_depth=short,
        exact_shares=shares,
        exact_notional=notional,
        exact_fees=fees,
        fees_approximate=approximate,
    )


def vwap_for_shares(
    levels: Sequence[BookLevel], shares: float, fee: FeeTerms | None = None
) -> Fill:
    """Fill ``shares`` against ``levels`` (best first). ``average_price`` is the VWAP."""
    if not shares >= 0:
        raise ValueError("shares must be ≥ 0")
    fee = fee or FeeTerms()
    remaining = _exact(shares)
    filled = notional = fees = Fraction(0)
    used, approximate = 0, False
    for level in levels:
        if remaining <= 0:
            break
        take = min(_exact(level.size), remaining)
        if take <= 0:
            continue
        price = _exact(level.price)
        per, exact = fee.exact_fee(level.price)
        approximate |= not exact
        filled += take
        notional += take * price
        fees += take * per
        remaining -= take
        used += 1
    return _fill(shares, filled, notional, fees, used, remaining > 0, approximate)


def shares_for_budget(
    levels: Sequence[BookLevel], budget: float, fee: FeeTerms | None = None
) -> Fill:
    """Buy as many shares as ``budget`` (fees included) affords from ``levels`` (asks)."""
    if not budget >= 0:
        raise ValueError("budget must be ≥ 0")
    fee = fee or FeeTerms()
    remaining = _exact(budget)
    filled = notional = fees = Fraction(0)
    used, approximate, exhausted = 0, False, True
    for level in levels:
        price, size = _exact(level.price), _exact(level.size)
        per, exact = fee.exact_fee(level.price)
        unit = price + per
        if remaining <= 0:
            exhausted = False
            break
        if unit <= 0 or size <= 0:
            continue
        take = min(size, remaining / unit)
        approximate |= not exact
        filled += take
        notional += take * price
        fees += take * per
        remaining -= take * unit
        used += 1
        if take < size:
            exhausted = False
            break
    # The visible book ran out with budget left over.
    return _fill(None, filled, notional, fees, used, exhausted and remaining > 0, approximate)


def visible_shares(levels: Sequence[BookLevel]) -> float:
    return float(sum((_exact(level.size) for level in levels), Fraction(0)))
