"""Public liquidity reward configuration for one condition, never account earnings."""

from __future__ import annotations

import math
import re
from datetime import UTC, date, datetime
from typing import Literal
from urllib.parse import urlencode

from pydantic import Field, model_validator

from polyberg.config import get_max_context_age_hours
from polyberg.http import ReadOnlyHttpClient
from polyberg.research.models import Identification, StrictModel, utcnow
from polyberg.research.public import CLOB

MAX_PAGES = 4
END = "LTE="


class RewardConfig(StrictModel):
    id: int = Field(ge=0)
    asset_address: str = Field(pattern=r"^0x[0-9a-fA-F]{40}$")
    start_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    rate_per_day: float = Field(ge=0)
    total_rewards: float = Field(ge=0)
    total_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def ordered_dates(self):
        if date.fromisoformat(self.start_date) > date.fromisoformat(self.end_date):
            raise ValueError("Invalid reward window")
        return self


class RewardTerms(StrictModel):
    min_size_shares: float = Field(ge=0)
    max_spread_cents: float = Field(ge=0)
    configs: list[RewardConfig]


class RewardObservation(StrictModel):
    """One immutable read attempt. Only complete, identified pages supply terms."""

    retrieved_at: str
    source_url: str | None
    sponsored: bool
    result: Literal["observed", "unidentified", "missing", "incomplete", "malformed", "failed"]
    terms: RewardTerms | None = None

    def status(self, now: datetime) -> str:
        if self.terms is None:
            return self.result
        observed = datetime.fromisoformat(self.retrieved_at)
        age = (now - observed).total_seconds() / 3600
        if age < 0:
            return "unknown"
        # Never roll a historical observation into a different day's schedule.
        limit = get_max_context_age_hours()
        today = now.astimezone(UTC).date()
        if not math.isfinite(limit) or age > limit or today != observed.astimezone(UTC).date():
            return "stale"
        # The API gives calendar dates without exact instants or an inclusivity rule.
        # Leave a full day of uncertainty around each boundary in either direction.
        uncertain = False
        for config in self.terms.configs:
            since = (today - date.fromisoformat(config.start_date)).days
            until = (date.fromisoformat(config.end_date) - today).days
            if since > 1 and until > 1 and config.rate_per_day > 0:
                return "active"
            if since >= -1:
                # Near a boundary, a zero rate or an unexpectedly expired row
                # does not prove the absence of current rewards.
                uncertain = True
        return "unknown" if uncertain else "inactive"


def _terms(row: dict, condition: str, assets: dict[str, str]) -> RewardTerms:
    if not isinstance(row.get("condition_id"), str) or row["condition_id"].lower() != condition:
        raise ValueError("Wrong reward condition")
    tokens = row["tokens"]
    if not isinstance(tokens, list) or len(tokens) != len(assets):
        raise ValueError("Incomplete reward tokens")
    for token in tokens:
        if (
            not isinstance(token, dict)
            or not isinstance(token.get("outcome"), str)
            or assets.get(token["token_id"]) != token["outcome"].casefold()
        ):
            raise ValueError("Wrong reward token")
    if len({t["token_id"] for t in tokens}) != len(assets):
        raise ValueError("Duplicate reward token")
    configs = row["rewards_config"]
    if not isinstance(configs, list) or not all(isinstance(c, dict) for c in configs):
        raise ValueError("Malformed reward configuration")
    return RewardTerms(
        min_size_shares=row["rewards_min_size"],
        max_spread_cents=row["rewards_max_spread"],
        configs=[
            RewardConfig(**{k: c[k] for k in RewardConfig.model_fields if k in c}) for c in configs
        ],
    )


def collect(
    client: ReadOnlyHttpClient, identity: Identification, *, sponsored: bool = True
) -> RewardObservation:
    condition = (identity.condition_id or "").lower()
    assets = {o.asset_id: o.label.casefold() for o in identity.outcomes if o.asset_id and o.label}
    params = {"sponsored": "true" if sponsored else "false"}
    source = None

    def finish(result, terms=None):
        return RewardObservation(
            retrieved_at=utcnow(),
            source_url=source,
            sponsored=sponsored,
            result=result,
            terms=terms,
        )

    if (
        not re.fullmatch(r"0x[0-9a-f]{64}", condition)
        or not assets
        or len(assets) != len(identity.outcomes)
    ):
        return finish("unidentified")
    path = f"/rewards/markets/{condition}"
    source = f"{CLOB}{path}?{urlencode(params)}"
    seen = set()
    terms = None
    for _ in range(MAX_PAGES):
        try:
            page = client.get_json(path, params=params)
        except (RuntimeError, OSError, ValueError, OverflowError, RecursionError):
            return finish("failed")
        try:
            if not isinstance(page, dict) or not isinstance(page["data"], list):
                return finish("malformed")
            rows, cursor = page["data"], page["next_cursor"]
            if type(page["count"]) is not int or page["count"] != len(rows):
                return finish("incomplete")
            if not rows:
                return finish("missing" if terms is None and cursor == END else "incomplete")
            for row in rows:
                if not isinstance(row, dict):
                    return finish("malformed")
                current = _terms(row, condition, assets)
                if terms is None:
                    terms = current
                elif (
                    terms.min_size_shares != current.min_size_shares
                    or terms.max_spread_cents != current.max_spread_cents
                ):
                    return finish("incomplete")
                else:
                    terms.configs.extend(current.configs)
            if cursor == END:
                keys = {(c.id, c.asset_address.lower()) for c in terms.configs}
                if len(keys) != len(terms.configs):
                    return finish("incomplete")
                return finish("observed", terms)
            if (
                not isinstance(cursor, str)
                or not cursor.strip()
                or len(cursor) > 512
                or cursor in seen
            ):
                return finish("incomplete")
            seen.add(cursor)
            params = {**params, "next_cursor": cursor}
        except (KeyError, TypeError, ValueError, OverflowError):
            return finish("malformed")
    return finish("incomplete")
