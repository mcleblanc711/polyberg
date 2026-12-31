"""Compare hypothetical bids with an ask-side benchmark on one saved public book."""

from __future__ import annotations

import re
from decimal import Decimal, localcontext
from typing import Annotated

from pydantic import Field

from polyberg.research.models import BookDepth, SnapshotDepth, StrictModel

Amount = Annotated[str, Field(pattern=r"^(?:[0-9]{1,18}(?:[.][0-9]{1,18})?|[.][0-9]{1,18})$")]


class EntryInputs(StrictModel):
    snapshot_id: int = Field(ge=1, le=9223372036854775807)
    outcome_id: str = Field(min_length=1, max_length=200)
    shares: Amount
    bids: list[Amount] = Field(min_length=1, max_length=50)
    fee_rate: Amount
    value: Amount
    if_filled: Amount | None = None


def _text(x: Decimal) -> str:
    return format(x.normalize(), "f")


def _ratio(numerator: Decimal, denominator: Decimal) -> str:
    with localcontext(prec=18):
        return _text(numerator / denominator)


def _check_book(book: BookDepth) -> Decimal:
    if book.warnings or not book.bids or not book.asks or not book.tick_size:
        raise ValueError("Need a complete saved book without warnings and with a tick size")
    if not re.fullmatch(r"[0-9]*[.]?[0-9]+", book.tick_size):
        raise ValueError("Invalid saved tick size")
    tick = Decimal(book.tick_size)
    if not 0 < tick < 1:
        raise ValueError("Invalid saved tick size")
    for side, reverse in ((book.bids, True), (book.asks, False)):
        prices = [Decimal(level.price) for level in side]
        if prices != sorted(set(prices), reverse=reverse):
            raise ValueError("Saved prices must be unique and best first")
        if any(not 0 < price < 1 or price % tick for price in prices):
            raise ValueError("Invalid or off-tick saved price")
    if book.best_bid >= book.best_ask:
        raise ValueError("Locked or crossed saved book")
    return tick


def _benchmark(book: BookDepth, shares: Decimal, rate: Decimal, value: Decimal):
    """Walk each ask once. A partial book cannot price the requested size."""
    remaining = shares
    gross = fees = Decimal(0)
    for level in book.asks:
        price = Decimal(level.price)
        take = min(remaining, Decimal(level.size))
        gross += take * price
        fees += take * rate * price * (1 - price)
        remaining -= take
        if not remaining:
            break
    total = gross + fees
    surplus = None if remaining else shares * value - total
    return {
        "status": "insufficient_depth" if remaining else "priced",
        "shares_covered": _text(shares - remaining),
        "gross_for_covered": _text(gross),
        "fees_for_covered": _text(fees),
        "full_cost": None if remaining else _text(total),
        "all_in_vwap": None if remaining else _ratio(total, shares),
        "full_surplus": None if surplus is None else _text(surplus),
    }, surplus


def entry_study(snapshot: SnapshotDepth, inputs: EntryInputs) -> dict:
    """No account state, persistence, live reads, fill model or order actions."""
    book = snapshot.books.get(inputs.outcome_id)
    outcomes = [o for o in snapshot.identification.outcomes if o.outcome_id == inputs.outcome_id]
    if (
        snapshot.snapshot_id != inputs.snapshot_id
        or not book
        or len(outcomes) != 1
        or not book.asset_id
        or book.asset_id != outcomes[0].asset_id
    ):
        raise ValueError("No matching outcome depth in that snapshot")
    shares, rate = Decimal(inputs.shares), Decimal(inputs.fee_rate)
    value, conditional = Decimal(inputs.value), Decimal(inputs.if_filled or inputs.value)
    if shares <= 0 or any(not 0 <= amount <= 1 for amount in (rate, value, conditional)):
        raise ValueError("Shares must be positive and values and rate must be in [0, 1]")
    bids = sorted(map(Decimal, inputs.bids))
    if len(bids) != len(set(bids)):
        raise ValueError("Duplicate candidate bid")
    # Exact fixed-point sums and products, including the quadratic taker fee.
    width = max(
        [38, len(book.tick_size or "")]
        + [max(len(level.price), len(level.size)) for level in book.bids + book.asks]
    )
    with localcontext(prec=4 * width + len(str(len(book.asks) + len(book.bids)))):
        tick = _check_book(book)
        if any(not 0 < p < book.best_ask or p % tick for p in bids):
            raise ValueError("Bids must be positive, on tick and strictly below the best ask")
        benchmark, immediate = _benchmark(book, shares, rate, value)
        # New entrant joining behind everyone displayed at this price. Process
        # candidates from high to low so the book needs only one pass.
        depth = {Decimal(row.price): Decimal(row.size) for row in book.bids}
        levels = iter(depth.items())
        level = next(levels, None)
        above = Decimal(0)
        rows = []
        for bid in reversed(bids):
            while level and level[0] > bid:
                above += level[1]
                level = next(levels, None)
            same = depth.get(bid, Decimal(0))
            edge = shares * (conditional - bid)
            ratio = None
            if immediate is None:
                comparison = "insufficient_depth"
            elif immediate <= 0:
                comparison = "benchmark_no_better_than_waiting"
            elif edge < immediate:
                comparison = "full_fill_below_benchmark"
            else:
                comparison = "threshold"
                ratio = _ratio(immediate, edge)
            rows.append(
                {
                    "bid": _text(bid),
                    "strictly_above": _text(above),
                    "at_price": _text(same),
                    "ahead_if_join_last": _text(above + same),
                    "full_cost": _text(shares * bid),
                    "full_surplus_if_filled": _text(edge),
                    "comparison": comparison,
                    "fill_fraction_to_tie": ratio,
                    "value_to_tie_at_full_fill": (
                        _ratio(shares * bid + immediate, shares)
                        if immediate is not None and immediate > 0
                        else None
                    ),
                }
            )
        rows.reverse()
        for previous, row in zip(rows, rows[1:], strict=False):
            row["shares_bypassed_vs_previous"] = _text(
                Decimal(previous["ahead_if_join_last"]) - Decimal(row["ahead_if_join_last"])
            )
            row["extra_cost_vs_previous"] = _text(
                Decimal(row["full_cost"]) - Decimal(previous["full_cost"])
            )
            # For equal requested sizes and conditional values, a costlier
            # bid must fill more shares on average to offset its lower edge.
            edge = Decimal(row["full_surplus_if_filled"])
            row["fill_multiplier_to_tie_previous"] = (
                _ratio(Decimal(previous["full_surplus_if_filled"]), edge) if edge > 0 else None
            )
    return {
        "market_id": snapshot.identification.market_id,
        "snapshot_id": snapshot.snapshot_id,
        "outcome_id": inputs.outcome_id,
        "label": outcomes[0].label,
        "retrieved_at": book.retrieved_at,
        "book_timestamp": book.book_timestamp,
        "source_url": book.source_url,
        "tick_size": book.tick_size,
        "best_bid": book.bids[0].price,
        "best_ask": book.asks[0].price,
        "shares": inputs.shares,
        "fee_rate": inputs.fee_rate,
        "value": inputs.value,
        "value_if_filled": inputs.if_filled or inputs.value,
        "wait_surplus": "0",
        "ask_benchmark": benchmark,
        "passive_alternatives": rows,
        "assumptions": [
            "Saved book. Each hypothetical bid joins behind visible shares at its price.",
            "Existing orders are not removed. Repricing and cancellations can change priority.",
            "Taker fee per share = supplied rate × p × (1-p), unrounded. No maker fees or rewards.",
            "Fill fraction is a break-even threshold only. Unfilled shares stay in cash.",
            "No fallback purchase, capital cost, minimum size or trading eligibility check.",
        ],
    }
