"""Propose measurement specs from Polymarket's IMF PortWatch transit-call rules (M04).

Deterministic and strict: each supported family is one exact sentence pattern, taken from the
rule texts Polymarket publishes for chokepoint transit markets. A proposal needs that sentence,
and a resolution source naming the same chokepoint; a rule that does not restate the vessel
scope gets a marker scope that only matches other such rules. Where the rule says
"the number specified in the title" (or "the listed value"), the threshold is read from the
market's question. Anything the parser cannot read fully yields no proposal and a reason, never
a partial guess. Proposals are always ``proposed``: a person verifies them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from polyberg.research.measurement import SpecFields

SOURCE = "parser:portwatch"
_MONTHS = (
    "January February March April May June July August September October November December"
).split()
_DATE = r"((?:" + "|".join(_MONTHS) + r") \d{1,2}, \d{4})"
_CHOKEPOINTS = {
    "hormuz": ("Strait of Hormuz", "Hormuz Strait"),
    "bab_el_mandeb": ("Bab el-Mandeb Strait", "Bab-el-Mandeb Strait", "Strait of Bab el-Mandeb"),
    "suez": ("Suez Canal",),
    "panama": ("Panama Canal",),
    "malacca": ("Malacca Strait", "Strait of Malacca"),
}
_TITLE_WORD = {"hormuz": "hormuz", "bab_el_mandeb": "bab", "suez": "suez", "panama": "panama",
               "malacca": "malacca"}  # fmt: skip
_CHOKE = "(" + "|".join(re.escape(n) for names in _CHOKEPOINTS.values() for n in names) + ")"
_TITLE = "the number specified in the title"
UNSTATED_SCOPE = "not restated in the rules (the IMF PortWatch transit-calls total)"
_LISTED = "the listed value"


@dataclass(frozen=True)
class Family:
    name: str
    pattern: str
    aggregation: str
    # Where the window and threshold come from.
    window: str  # "range" (two dates), "on" (one date), "creation" (creation .. date)
    threshold: str  # "title_at_least", "title_any", "text"


_FAMILIES = (
    Family("weekly_total",
           rf"This market will resolve to “Yes” if the total number of transit calls through the "
           rf"{_CHOKE} from {_DATE} to {_DATE}, according to IMF PortWatch, is at least {_TITLE}\.",
           "SUM", "range", "title_at_least"),
    Family("period_total",
           rf"This market will resolve according to the (?:finalized )?total number of transit "
           rf"calls that IMF Portwatch reports for the {_CHOKE} for all days from {_DATE},? "
           rf"through {_DATE}, inclusive\.",
           "SUM", "range", "title_any"),
    Family("daily_max_in_period",
           rf"This market will resolve to “Yes” if the number of transit calls through the "
           rf"{_CHOKE} on any single date from {_DATE} to {_DATE}, according to IMF PortWatch, is "
           rf"at least {_TITLE}\.",
           "MAX", "range", "title_at_least"),
    Family("daily_max_since_creation",
           rf"This market will resolve to “Yes” if any finalized daily number of transit calls "
           rf"\(“Arrivals of Ships”\) for the {_CHOKE} reported by IMF Portwatch is equal to or "
           rf"above {_LISTED} for any date between market creation and {_DATE}\.",
           "MAX", "creation", "title_at_least"),
    Family("daily_max_since_creation_published",
           rf"This market will resolve to “Yes” if IMF Portwatch publishes a daily number of "
           rf"transit calls \(“Arrivals of Ships”\) for the {_CHOKE} equal to or above {_LISTED} "
           rf"for any date between market creation and {_DATE}\.",
           "MAX", "creation", "title_at_least"),
    Family("rolling_mean_on",
           rf"This market will resolve to “Yes” if the (\d+)-day moving average of transit calls "
           rf"through the {_CHOKE} for {_DATE}, according to IMF PortWatch, is at least "
           rf"{_TITLE}\.",
           "ROLLING_MEAN_ON", "on", "title_at_least"),
    Family("rolling_mean_on_band",
           rf"This market will resolve according to the (\d+)-day moving average of transit calls "
           rf"\(“Arrivals of Ships”\) for the {_CHOKE} that IMF Portwatch reports for {_DATE}\.",
           "ROLLING_MEAN_ON", "on", "title_any"),
    Family("rolling_mean_reaches",
           rf"This market will resolve to “Yes” if the (\d+)-day moving average of transit calls "
           rf"through the {_CHOKE} for any single date between market creation and {_DATE}, "
           rf"according to IMF PortWatch, is at least {_TITLE}\.",
           "MAX_ROLLING_MEAN", "creation", "title_at_least"),
    Family("rolling_mean_reaches_level",
           rf"This market will resolve to “Yes” if IMF Portwatch publishes a (\d+)-day moving "
           rf"average of transit calls \(“Arrivals of Ships”\) for the {_CHOKE} equal to or above "
           rf"(\d+(?:\.\d+)?) for any date between market creation and {_DATE}\.",
           "MAX_ROLLING_MEAN", "creation", "text"),
)  # fmt: skip

_SCOPE_LEAD = (
    r"(?:Transit calls include|Daily transit calls include|The number of daily transit "
    r"calls/arrivals includes|Daily figures are the total transit calls by)"
)
# Vessel types as the rules spell them. A scope clause must list only these, so a clause the
# parser cannot read declines instead of being mistaken for "not stated".
_VESSEL = r"(?:container|dry bulk|roll-on/roll-off|ro-ro|general cargo|tanker|bulk|cargo|lng|lpg)"
_SCOPE = re.compile(
    rf"{_SCOPE_LEAD} ({_VESSEL}(?:(?:, and |, | and ){_VESSEL})*) (?:ships|vessels)"
    # The clause must end where the real texts end it; anything else (a tonnage, a flag, an
    # exclusion) is a restriction the parser does not read, so the scope is declined.
    r"(?:\.|,? that IMF Port[Ww]atch publishes for each date\.)"
)
_SCOPE_ANY = re.compile(_SCOPE_LEAD)
# Anything that talks about which ships count: vessel types, ships or vessels themselves, size
# or flag. After the sentences the parser reads (the measurement sentence, the scope clause, the
# resolution source and the stock line below) are set aside, none of this may remain, or the
# rules qualify the scope in a way the parser does not read.
_VESSEL_TALK = re.compile(
    r"\b(?:container|dry bulk|bulk|roll-on|ro-ro|general cargo|cargo|tanker|lng|lpg|ships?|"
    r"vessels?|carriers?|tonn\w*|deadweight|dwt|teu|flag\w*|fleet)\b",
    re.IGNORECASE,
)
_STOCK = re.compile(r"Ships not reported by IMF Port[Ww]atch will not be considered\.")
_SOURCE = re.compile(
    rf"The resolution source for this market will be IMF Port[Ww]atch, specifically the "
    rf"(?:[Tt]ransit [Cc]alls|“Arrivals of Ships”) data published for the {_CHOKE} at "
    rf"https://portwatch\.imf\.org/",
    re.IGNORECASE,
)
_STICKY = "they will not disqualify a previously published data point from qualifying"
_FINAL = (
    "Revisions made after that point will not be considered",
    "Revisions to previously published data points after data is published for the final date "
    "of the specified period, however, will not be considered",
)
_CHART = (
    "The figure shown in the chart will be used for settlement. If the chart is unavailable, "
    "the downloadable figure, rounded to the nearest whole number, will be used."
)
_HALF_UP = "rounded to the nearest whole number, with .5 rounded up"
_UNROUNDED_WINS = "the unrounded value will be used"
_N = r"(\d[\d,]*(?:\.\d+)?)"
_TITLE_FORMS = (
    (re.compile(rf"(?<![\d-]){_N}\+"), ">="),
    (re.compile(rf"\bat least {_N}\b"), ">="),
    (re.compile(rf"\b{_N} or more\b"), ">="),
    (re.compile(rf"\bfewer than {_N}\b"), "<"),
    (re.compile(rf"\b{_N}-{_N} ships\b"), "between"),
    (re.compile(rf"\bbetween {_N} and {_N}\b"), "between"),
)
_BARE = re.compile(rf"^Will {_N} ships\b")


@dataclass
class Proposal:
    fields: SpecFields | None
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    source: str = SOURCE


def _date(text: str) -> str:
    month, rest = text.split(" ", 1)
    day, year = rest.split(", ")
    return date(int(year), _MONTHS.index(month) + 1, int(day)).isoformat()


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _chokepoint(name: str) -> str:
    for key, names in _CHOKEPOINTS.items():
        if name.lower() in (n.lower() for n in names):
            return key
    raise AssertionError(name)


def _title_condition(question: str, family: Family) -> tuple[str, list[float]] | str:
    found = []
    for pattern, operator in _TITLE_FORMS:
        for match in pattern.finditer(question):
            found.append((operator, [_number(g) for g in match.groups()]))
    if not found and family.name.startswith("daily_max_since_creation"):
        bare = _BARE.search(question)
        if bare:
            found.append((">=", [_number(bare.group(1))]))
    if len(found) != 1:
        return f"the title states {len(found)} thresholds, not exactly one"
    operator, numbers = found[0]
    if family.threshold == "title_at_least" and operator != ">=":
        return "the rule says 'at least' the title's number, but the title states another condition"
    return operator, numbers


def parse(question: str, rules_text: str, trading_start: str | None) -> Proposal:
    """A proposed spec for one market, or no proposal and the reason. Never raises on text."""
    try:
        return _parse(question, rules_text, trading_start)
    except ValueError as exc:  # an impossible date, or fields SpecFields rejects
        return Proposal(None, f"the rules text could not be read ({exc})")


def _parse(question: str, rules_text: str, trading_start: str | None) -> Proposal:
    matches = [
        (family, match)
        for family in _FAMILIES
        for match in [re.search(family.pattern, rules_text)]
        if match
    ]
    if not matches:
        return Proposal(None, "the rules' measurement sentence is not a supported PortWatch "
                              "transit-calls family")  # fmt: skip
    if len(matches) > 1:
        return Proposal(None, "the rules match more than one PortWatch family")
    family, match = matches[0]
    groups = list(match.groups())
    rolling = family.aggregation in ("ROLLING_MEAN_ON", "MAX_ROLLING_MEAN")
    rolling_days = int(groups.pop(0)) if rolling else None
    key = _chokepoint(groups.pop(0))
    if _TITLE_WORD[key] not in question.lower():
        return Proposal(None, f"the title does not name the rules' chokepoint ({key})")
    source = _SOURCE.search(rules_text)
    if source is None or _chokepoint(source.group(1)) != key:
        return Proposal(None, "the resolution source is not IMF PortWatch transit calls for the "
                              "same chokepoint")  # fmt: skip
    warnings: list[str] = []
    scope = _SCOPE.search(rules_text)
    read = [match.span(), source.span(), *(m.span() for m in _STOCK.finditer(rules_text))]
    if scope is not None:
        read.append(scope.span())
    rest = rules_text
    for start, end in read:  # blank out what the parser reads, keeping offsets
        rest = rest[:start] + " " * (end - start) + rest[end:]
    if _SCOPE_ANY.search(rest) or _VESSEL_TALK.search(rest):
        # Some other sentence says which ships count (a tonnage, a flag, a type, an exclusion)
        # or a scope clause is not a plain list: the parser cannot read the scope fully.
        return Proposal(None, "the rules' vessel scope could not be read")
    if scope is not None:
        vessel_scope = ", ".join(re.split(r", and |, | and ", scope.group(1)))
    else:
        vessel_scope = UNSTATED_SCOPE
        warnings.append("The rules do not restate which vessel types count; this spec derives "
                        "only with specs that also leave it unstated")  # fmt: skip

    level = _number(groups.pop(0)) if family.threshold == "text" else None
    if family.window == "range":
        start, end = _date(groups[0]), _date(groups[1])
    elif family.window == "on":
        start = end = _date(groups[0])
    else:
        end = _date(groups[0])
        start = trading_start[:10] if trading_start else None
        if start is None:
            warnings.append("Market creation date unknown: the window start is left empty, so "
                            "window-containment rules will not use this spec")  # fmt: skip
        elif start > end:
            return Proposal(None, "the market was created after the rule's final date")

    note = None
    if family.threshold == "text":
        operator, numbers = ">=", [level]
    else:
        condition = _title_condition(question, family)
        if isinstance(condition, str):
            return Proposal(None, condition)
        operator, numbers = condition
        note = f"Threshold read from the title: {question}"
    threshold = numbers[0] if operator != "between" else None
    band = numbers if operator == "between" else [None, None]

    if _STICKY in rules_text:
        revision = "sticky_first_qualifying"
    elif any(sentence in rules_text for sentence in _FINAL):
        revision = "final_published"
    else:
        revision = "unknown"
        warnings.append("The rules do not state a recognised revision policy")

    rounding = None
    if rolling:
        if _CHART in rules_text:
            rounding = "whole_number_chart"
        elif _HALF_UP in rules_text and _UNROUNDED_WINS not in rules_text:
            rounding = "whole_number_half_up"
        else:
            warnings.append("The rules do not settle how the moving average is rounded; mean "
                            "derivations will not use this spec")  # fmt: skip

    fields = SpecFields(
        observable_key=f"portwatch:{key}:transit_calls",
        aggregation=family.aggregation,
        window_start=start,
        window_end=end,
        rolling_days=rolling_days,
        operator=operator,
        threshold=threshold,
        band_low=band[0],
        band_high=band[1],
        rounding=rounding,
        revision_policy=revision,
        vessel_scope=vessel_scope,
        rule_quote=match.group(0),
        note=note,
    )
    return Proposal(fields, None, warnings)
