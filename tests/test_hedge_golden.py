"""Byte-identical pins for ``polyberg legacy hedge`` (JSON and markdown).

The expected files under ``tests/fixtures/hedge_golden/`` were recorded from the
pre-M02 calculator (before ``hedge.py`` moved onto ``polyberg.scenarios``) against
the synthetic context in ``tests/fixtures/hedge_golden/context``. They must not be
re-recorded to make a refactor pass: a difference here is a behaviour change.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path

import pytest

from polyberg import legacy_cli

GOLDEN = Path(__file__).parent / "fixtures" / "hedge_golden"

CASES = {
    # complete neg-risk family (locked profit), incomplete family, unverified family
    "holdings": [],
    # adds the single-leg custom group
    "all_groups": ["--all-groups"],
    # custom group: held 3rd + what-if 2nd (the election shape, no constraint verified)
    "whatif_custom": ["--leg", "solo_b:YES:0.05:60"],
    # incomplete neg-risk family, what-if legs only
    "whatif_incomplete": [
        "--no-holdings",
        "--leg",
        "cpi_lo:NO:0.15:10",
        "--leg",
        "cpi_top:YES:0.0333:300",
    ],
    # complete family, residual infeasible, held + what-if on the same band
    "event_complete": ["--event", "ships", "--leg", "ships_lt25:YES:0.6:5"],
    # unverified family forced by --event
    "event_unverified": ["--event", "peace", "--leg", "peace_jun:NO:0.81:12.5"],
    # nothing to show
    "empty": ["--no-holdings"],
}


def _run(args: list[str]) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = legacy_cli.main(["hedge", "--context-dir", str(GOLDEN / "context"), *args])
    assert rc == 0
    return buf.getvalue()


@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("fmt", ["json", "md"])
def test_legacy_hedge_output_is_byte_identical(name: str, fmt: str) -> None:
    flags = ["--json"] if fmt == "json" else []
    expected = (GOLDEN / f"{name}.{fmt}").read_text(encoding="utf-8")
    assert _run([*CASES[name], *flags]) == expected
