import json
import subprocess
from decimal import Decimal

import pytest

from polyberg import desk
from polyberg.desk_eval import evaluate, fifo


def test_scores_keep_first_and_exclude_late():
    card = dict(market="1", forecasts={"astra": 0.75}, topic="test", horizon="day", baseline=0.5)
    data = [dict(card, id=str(i), at=str(i)) for i in range(3)]
    data.append(dict(market="1", result="Yes", resolved_at="2"))
    result = evaluate(data)
    assert set(result["all_forecasts"]) == {"0", "1"}
    summary = result["first_forecasts"]["astra/all"]
    assert (summary["n"], summary["score"], summary["improvement"]) == (1, 0.0625, 0.1875)
    data[-1]["result"] = "void"
    assert not evaluate(data)["first_forecasts"]


def test_fifo():
    buy = dict(side="BUY", price=".3", shares=10, fees=".1")
    sell = dict(side="SELL", price=".6", shares=4, fees=".1")
    result = fifo([buy, sell])
    assert result["open"] == "6"
    assert Decimal(result["realized"]) == Decimal("1.06")
    assert Decimal(fifo([buy, sell], 1)["realized"]) == Decimal("5.20")
    assert fifo([sell])["realized"] is None


def test_snapshot_rejects_secrets_and_preserves_missing():
    p = {"unmatched": []}
    mid = {"1": {"status": "failed"}}
    sid, files = desk.render(p, mid, [], {}, {})
    assert sid == desk.sha(files["latest/manifest.json"])
    assert "unavailable" in files["latest/markets.md"]
    with pytest.raises(ValueError):
        desk.render(dict(p, name="0x" + "a" * 40), mid, [], {}, {})


def test_public_guard_blocks_intermediate_leak(tmp_path):
    from pathlib import Path

    guard = Path("scripts/public_guard.py").resolve()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path).strip()

    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Test")
    git("commit", "--allow-empty", "-qm", "start")
    old = git("rev-parse", "HEAD")
    (tmp_path / "watchlist.json").write_text(json.dumps([]))
    git("add", ".")
    git("commit", "-qm", "bad")
    git("rm", "watchlist.json")
    git("commit", "-qm", "removed")
    import sys

    assert (
        subprocess.run(
            [sys.executable, str(guard), "push"],
            cwd=tmp_path,
            input=b"local " + git("rev-parse", "HEAD") + b" remote " + old + b"\n",
        ).returncode
        == 1
    )


def test_journal_pins_market_and_checks_duplicate_fills(monkeypatch, tmp_path):
    import io
    import sqlite3
    from argparse import Namespace
    from types import SimpleNamespace

    monkeypatch.setattr(desk, "ROOT", tmp_path)
    monkeypatch.setattr(desk, "guard", lambda path: None)
    manifest = desk.dump({"markets": {"123": {"baseline": 0.42}}})
    monkeypatch.setattr(desk, "git", lambda *args: manifest)
    data = dict(
        market="123",
        snapshot=desk.sha(manifest),
        topic="example",
        horizon="week",
        outcome="No",
        action="monitor",
        forecasts={"astra": 0.32},
        thesis="Example",
    )
    monkeypatch.setattr(desk.sys, "stdin", io.StringIO(json.dumps(data)))
    desk.record({}, SimpleNamespace(op="add"))
    (card,) = desk.events()
    assert card["baseline"] == 0.42
    db = tmp_path / "ledger.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE trades_raw(trade_id,timestamp,side,action,outcome,shares,price,fees)"
    )
    conn.execute(
        "INSERT INTO trades_raw VALUES('1','2026-01-01T12:00:00Z','BUY','BUY','NO',2,.4,0)"
    )
    conn.commit()
    conn.close()
    cfg = {"polygraph_db": str(db)}
    link = Namespace(op="link", decision=card["id"], trade="1")
    desk.record(cfg, link)
    with pytest.raises(ValueError):
        desk.record(cfg, link)
    assert desk.score(cfg, desk.events())["trades"][card["id"]]["open"] == "2"


def test_sync_failure_does_not_publish(monkeypatch, tmp_path):
    monkeypatch.setattr(desk, "CONF", tmp_path)
    monkeypatch.setattr(desk, "guard", lambda path: None)
    config = tmp_path / "config.toml"
    config.write_text("")
    config.chmod(0o600)
    import sqlite3

    monkeypatch.setattr(desk, "db_open", lambda path: sqlite3.connect(":memory:"))
    monkeypatch.setattr(desk, "sync", lambda *args: False)
    with pytest.raises(ValueError, match="sync"):
        desk.collect({})
