"""Offline displayed liquidity for a single pinned research refresh."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, localcontext

from polyberg.research.models import (
    SHARE_PATTERN,
    BookDepth,
    DepthLevel,
    DepthMetrics,
    DepthSide,
    LadderRow,
    MarketActivity,
    MarketEvidence,
    OutcomeEvidence,
    ResearchPacketV3,
    RewardEvidence,
)
from polyberg.research.workspace import Workspace


def _text(value: Decimal) -> str:
    return format(value, "f")


def _gap(a: Decimal, b: Decimal, tick: Decimal | None) -> int | None:
    if not tick or a % tick or b % tick:
        return None
    return max(0, int(abs(a - b) / tick) - 1)


def _side(
    levels: list[DepthLevel], tick: Decimal | None, shares: Decimal, reliable: bool
) -> DepthSide:
    total = notional = cost = Decimal(0)
    remaining = shares
    rows = []
    previous = None
    for level in levels:
        price, size = Decimal(level.price), Decimal(level.size)
        total += size
        notional += price * size
        take = min(size, remaining)
        cost += take * price
        remaining -= take
        rows.append(
            LadderRow(
                price=level.price,
                displayed_at_price=level.size,
                cumulative_shares=_text(total),
                cumulative_notional=_text(notional),
                empty_ticks_from_previous=_gap(previous, price, tick)
                if reliable and previous is not None
                else None,
            )
        )
        previous = price
    if not reliable or remaining:
        return DepthSide(
            levels=rows,
            status="insufficient_depth" if reliable else "unreliable",
            vwap=None,
            notional=None,
        )
    with localcontext(prec=18, rounding="ROUND_HALF_EVEN"):
        return DepthSide(
            levels=rows, status="priced", vwap=_text(cost / shares), notional=_text(cost)
        )


def metrics(book: BookDepth, shares: Decimal) -> DepthMetrics:
    """Keep sums exact, including the fractional last level. Round only the final ratio."""
    if not shares.is_finite() or shares <= 0:
        raise ValueError("Depth size must be positive")
    levels = book.bids + book.asks
    width = max(
        [len(_text(shares)), len(book.tick_size or "")]
        + [max(len(level.price), len(level.size)) for level in levels]
    )
    # Allow disjoint integer and fractional digits, a product, and carries.
    with localcontext(prec=4 * width + len(str(len(levels))) + 4):
        tick = Decimal(book.tick_size) if book.tick_size else None
        bid, ask = book.best_bid, book.best_ask
        reliable = all(w in {"Incomplete order book", "Malformed tick size"} for w in book.warnings)
        return DepthMetrics(
            best_bid=book.bids[0].price if book.bids else None,
            best_ask=book.asks[0].price if book.asks else None,
            empty_ticks_inside_spread=(
                _gap(bid, ask, tick) if reliable and bid is not None and ask is not None else None
            ),
            sell_into_bids=_side(book.bids, tick, shares, reliable),
            buy_from_asks=_side(book.asks, tick, shares, reliable),
        )


def evidence(
    w: Workspace, run: dict, size: str, now: datetime, threshold: float
) -> dict[str, MarketEvidence]:
    if not re.fullmatch(SHARE_PATTERN, size) or Decimal(size) <= 0:
        raise ValueError("Use a positive decimal share size")
    result = {}
    for mid in run["refreshed"]:
        market = run["markets"][mid]
        sid = market["snapshot_id"]
        depth = w.snapshot_depth(sid)
        outcomes = {}
        for oid, book in depth.books.items():
            raw = market["outcomes"][oid]
            freshness = "missing"
            if book is not None:
                if book.asset_id != market["assets"][oid] or raw["depth"]["snapshot_id"] != sid:
                    raise ValueError("Depth does not match the refresh")
                age = (now - datetime.fromisoformat(book.retrieved_at)).total_seconds() / 3600
                freshness = "future" if age < 0 else "stale" if age > threshold else "fresh"
            outcomes[oid] = OutcomeEvidence(
                components={
                    k: raw[k] for k in ("displayed", "book", "depth", "midpoint", "last_trade")
                },
                book=book,
                freshness=freshness,
                derived=metrics(book, Decimal(size)) if book else None,
            )
        read = w.snapshot_rewards(sid, now=now, max_age_hours=threshold)
        if read["observation"]:
            reward = RewardEvidence(status=read["status"], **read["observation"])
        else:
            reward = RewardEvidence(
                status="unrequested",
                result="unrequested",
                source_url=None,
                retrieved_at=None,
                sponsored=None,
                terms=None,
            )
        activity = w.store.one("SELECT data FROM market_activity WHERE snapshot_id=?", (sid,))
        result[mid] = MarketEvidence(
            snapshot_id=sid,
            status=market["status"],
            outcomes=outcomes,
            rewards=reward,
            activity=MarketActivity.model_validate_json(activity["data"]) if activity else None,
        )
    return result


def _price(side: DepthSide) -> str:
    return side.vwap if side.vwap is not None else side.status.replace("_", " ")


def _amount(value: float) -> str:
    text = _text(Decimal(str(value)))
    return text.rstrip("0").rstrip(".") if "." in text else text


def markdown(packet: ResearchPacketV3) -> list[str]:
    lines = [
        "## Displayed liquidity and rewards",
        "",
        f"Refresh {packet.refresh_id} · {packet.refresh_status} "
        f"· {packet.started_at} to {packet.finished_at}",
        "",
        f"VWAP uses {packet.depth_shares} shares against displayed levels before fees. "
        "Displayed size at a price cannot establish queue rank or guarantee a fill. "
        "Rewards describe configuration only. "
        "The canonical record below includes every returned level and source time.",
        "",
    ]
    for mid, market in sorted(packet.evidence.items()):
        reward = market.rewards
        lines.extend(
            [
                f"### Market {mid} · snapshot {market.snapshot_id} · {market.status}",
                "",
                f"Rewards {reward.status} · {reward.retrieved_at or 'no observation'}",
                "",
            ]
        )
        if reward.terms:
            lines.extend(
                [
                    f"Recorded minimum {_amount(reward.terms.min_size_shares)} shares · "
                    f"maximum spread {_amount(reward.terms.max_spread_cents)} cents",
                    "",
                ]
            )
        else:
            lines.extend(["Minimum size unknown (shares) · maximum spread unknown (cents)", ""])
        lines.extend(
            [
                "| Outcome ID | Book time | Freshness | Bid | Ask | Empty ticks inside spread | "
                "Buy VWAP | Sell VWAP |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for oid, outcome in sorted(market.outcomes.items()):
            d = outcome.derived
            if d is None:
                lines.append(f"| {oid} | — | missing | — | — | — | — | — |")
                continue
            gap = d.empty_ticks_inside_spread
            lines.append(
                f"| {oid} | {outcome.book.retrieved_at} | {outcome.freshness} | "
                f"{d.best_bid or '—'} | {d.best_ask or '—'} | {gap if gap is not None else '—'} | "
                f"{_price(d.buy_from_asks)} | {_price(d.sell_into_bids)} |"
            )
        lines.append("")
    return lines
