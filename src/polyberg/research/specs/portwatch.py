"""Propose measurement specs from Polymarket's IMF PortWatch transit-call rules (M04).

Deterministic and strict: each supported family is one exact sentence pattern, taken from the
rule texts Polymarket publishes for chokepoint transit markets. A proposal needs that sentence,
and a resolution source naming the same chokepoint; a rule that does not restate the vessel
scope gets a marker scope that only matches other such rules. Every other sentence must be known
boilerplate of these templates, so an unread qualification (a direction, an operator, a vessel
subset) declines rather than being dropped. Where the rule says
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
# Every other sentence must be one of these, verbatim (dates written <DATE>): the resolution
# timing, revision, rounding and data-integrity boilerplate of the supported templates, taken
# from the real rule texts. A sentence outside this list may qualify what is measured (a
# direction, an operator, a vessel subset), and the parser cannot tell, so it declines.
_BOILERPLATE = frozenset(
    (
        (
            'Additionally, if not all relevant data has been released and finalized within 14 '
            'calendar days of the end of the specified period, this market will resolve based on '
            'data published up to that point.'
        ),
        (
            'Any more granular or unrounded values will not be considered; if the value is '
            'presented with decimals in any format, it will be rounded to the nearest whole '
            'number, with .5 rounded up.'
        ),
        (
            'Data for a specific date must be finalized before it is considered for this market '
            "(namely, once the next date's data point is available, the previous one is "
            'finalized).'
        ),
        (
            'Data integrity issues refer only to clerical or other similar errors in the '
            'underlying data, and do not include cases where IMF Portwatch differs from '
            'alternative sources.'
        ),
        'However, they will not disqualify a previously published data point from qualifying.',
        (
            'IMF PortWatch typically publishes a rounded 7-day moving average in the chart on its '
            'chokepoint page and an unrounded figure in its downloadable files.'
        ),
        (
            'If any data is still unpublished 14 calendar days after the period’s final date, '
            'this market will resolve on the most recent data published at that time.'
        ),
        (
            'If no corrected value is published within that period, Polymarket will issue a '
            'Clarification to determine whether the originally published value may be eligible '
            'for resolution, or whether other action is required to preserve the orderly '
            'functioning of the Market.'
        ),
        (
            'If no data has been published for the final date of the specified period within 14 '
            'calendar days (ET) after the end of that period, this market will resolve based on '
            'data published up to that point.'
        ),
        (
            'If that data is still unpublished 14 calendar days after <DATE>, this market will '
            'resolve on the most recent data published at that time.'
        ),
        (
            'If the Resolution Source publishes a corrected value within that period, that value '
            'will be eligible for resolution.'
        ),
        (
            'If the chart is unavailable, the downloadable figure, rounded to the nearest whole '
            'number, will be used.'
        ),
        (
            'If the data for the final date of the specified timeframe has not been finalized by '
            'the end of the third calendar day (ET) after the day on which such data is first '
            'released, this market will resolve based on data published up to that point.'
        ),
        (
            'If the relevant data is not published within 14 calendar days of the specified date, '
            'this market will resolve based on the most recent data published up to that point.'
        ),
        (
            'In case of obvious data integrity issues (i.e., erroneous data), the market may '
            'remain open until the end of the third calendar day (ET) after the date on which '
            'such data is first released to allow for corrections.'
        ),
        (
            'In the case that the Resolution Source publishes data, sufficient to settle a '
            'Market, that is clearly erroneous and the result of technical or operational error, '
            'or of unauthorized interference with the Resolution Source or its data, the Market '
            'may remain open for a period of up to seven (7) calendar days (ET) from the time of '
            'the original release, in anticipation of a correction by the Resolution Source.'
        ),
        (
            'Only revisions to previously published data points made before all relevant data has '
            'been published will be considered.'
        ),
        (
            'Only revisions to previously published data points made before the applicable '
            'resolution time will be considered.'
        ),
        'Otherwise, this market will resolve to “No”.',
        (
            'Revisions made after that point will not be considered, unless subject to the data '
            'integrity clause below.'
        ),
        (
            'Revisions to previously published data points after data is published for <DATE>, '
            'however, will not be considered.'
        ),
        (
            'Revisions to previously published data points after data is published for the final '
            'date of the specified period, however, will not be considered.'
        ),
        (
            'Revisions to previously published data points made within this market’s timeframe '
            'will be considered.'
        ),
        (
            'Revisions to previously published data points, made within this market’s timeframe, '
            'will be considered.'
        ),
        'The figure shown in the chart will be used for settlement.',
        'The total is the sum of the daily figures for every date in the period.',
        (
            'This market will resolve as soon as IMF Portwatch publishes a 7-day moving average '
            'of transit calls equal to or above the specified level, or once data has been '
            'published for the final date in the specified period and no such value has been '
            'published.'
        ),
        (
            'This market will resolve as soon as IMF Portwatch publishes a daily number of '
            'transit calls equal to or above the specified level, or once data has been published '
            'for the final date in the specified period and no such value has been published.'
        ),
        (
            'This market will resolve as soon as a qualifying figure has been finalized or once '
            'all relevant data has been finalized.'
        ),
        'This market will resolve as soon as all relevant data has been published.',
        (
            'This market will resolve as soon as data has been published for the final date in '
            'the specified period.'
        ),
        'This market will resolve as soon as the relevant data has been published.',
        (
            'This market will resolve based on the whole-number value published by the resolution '
            'source for the specified date.'
        ),
        'This market will resolve once IMF PortWatch has published data for <DATE>.',
        (
            'This market will resolve once IMF PortWatch has published data for every date in the '
            'period.'
        ),
        (
            'Where an unrounded and rounded value provided by the resolution source differ with '
            'respect to the resolution of this market, the unrounded value will be used.'
        ),
    )
)  # fmt: skip
_MONTH_DATE = re.compile(
    r"(?:January|February|March|April|May|June|July|August|September|October|November|"
    r"December) \d{1,2}(?:, \d{4})?"
)
_SENTENCE = re.compile(r"(?<=[.”\"])\s+|\n+")


def _unread_sentence(rest: str) -> str | None:
    """The first sentence of ``rest`` that is not known boilerplate, if any.

    Whitespace is collapsed first, so a sentence wrapped across lines still matches.
    """
    for sentence in _SENTENCE.split(" ".join(rest.split())):
        sentence = sentence.strip()
        if sentence and _MONTH_DATE.sub("<DATE>", sentence) not in _BOILERPLATE:
            return sentence
    return None


_SOURCE = re.compile(
    rf"The resolution source for this market will be IMF Port[Ww]atch, specifically the "
    rf"(?:[Tt]ransit [Cc]alls|“Arrivals of Ships”) data published for the {_CHOKE} at "
    rf"https://portwatch\.imf\.org/pages/[0-9a-f]+(?:, both in the chart and through downloadable "
    rf"files)?\.",
    re.IGNORECASE,
)
_STICKY = "they will not disqualify a previously published data point from qualifying"
_FINAL = (
    "Revisions made after that point will not be considered",
    "Revisions to previously published data points after data is published for the final date "
    "of the specified period, however, will not be considered",
)
# The chart policy is two sentences; either one alone still states the chart rule.
_CHART_SETTLES = "The figure shown in the chart will be used for settlement."
_CHART_FALLBACK = (
    "If the chart is unavailable, the downloadable figure, rounded to the nearest whole number, "
    "will be used."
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
    unread = _unread_sentence(rest)
    if unread is not None:
        shown = unread if len(unread) <= 160 else unread[:157] + "..."
        return Proposal(None, f"the rules contain a sentence the parser does not read, which may "
                              f"restrict what is counted: {shown!r}")  # fmt: skip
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

    # Clauses are recognised with whitespace collapsed, so a line or paragraph break never
    # hides one (the stored rule quote stays verbatim).
    flat = " ".join(rules_text.split())
    if _STICKY in flat:
        revision = "sticky_first_qualifying"
    elif any(sentence in flat for sentence in _FINAL):
        revision = "final_published"
    else:
        revision = "unknown"
        warnings.append("The rules do not state a recognised revision policy")

    rounding = None
    chart = [s for s in (_CHART_SETTLES, _CHART_FALLBACK) if s in flat]
    stated = {"chart"} if chart else set()
    stated |= {"half_up"} if _HALF_UP in flat else set()
    stated |= {"unrounded"} if _UNROUNDED_WINS in flat else set()
    if len(stated) > 1:
        # Two settlement rules for the same figure (say, the chart's rounded value and an
        # "unrounded value will be used" override) cannot both hold; the parser will not pick.
        return Proposal(None, "the rules state more than one rounding for the settlement value")
    if rolling:
        if stated == {"chart"} and len(chart) == 2:
            rounding = "whole_number_chart"
        elif stated == {"half_up"}:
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
