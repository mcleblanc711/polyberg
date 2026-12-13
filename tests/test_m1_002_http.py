"""A broken HTTP response must not abort an otherwise usable research refresh."""

from http.client import BadStatusLine, IncompleteRead
from io import BytesIO
from traceback import format_exception

import pytest
from test_m1_003_depth import MID, NO, YES, client, ladder
from test_research import AT, SENTINEL, raw_market

from polyberg.http import HttpReadError, ReadOnlyHttpClient
from polyberg.research import public
from polyberg.research.models import canonical
from polyberg.research.packets import freeze
from polyberg.research.storage import Store
from polyberg.research.workspace import Workspace


class TruncatedBody(BytesIO):
    def read(self):
        raise IncompleteRead(SENTINEL.encode(), 100)


def truncated(request, timeout):
    return TruncatedBody()


def bad_status(request, timeout):
    raise BadStatusLine(SENTINEL)


@pytest.mark.parametrize("opener", [truncated, bad_status])
def test_protocol_failure_is_a_safe_read_error(opener):
    http = ReadOnlyHttpClient("https://example.invalid", opener=opener)
    with pytest.raises(HttpReadError) as exc:
        http.get_json("/book")
    assert type(exc.value) is HttpReadError
    assert SENTINEL not in "".join(format_exception(exc.value))


def test_truncated_book_preserves_provenance_and_next_market(tmp_path, monkeypatch):
    api = client()
    other = raw_market("900002")
    api.gamma.event["markets"].append(other)
    for token in ("90000210", "90000211"):
        api.clob.responses[token] = dict(ladder(token, 300), market=other["conditionId"])

    with Store(tmp_path / "research.db") as store:
        w = Workspace(store, api)
        monkeypatch.setattr(public, "utcnow", lambda: AT)
        w.follow("event:700001")
        before = w.show(MID).snapshot
        original = api.clob.get_json
        transport = ReadOnlyHttpClient("https://example.invalid", opener=truncated)

        def read(path, params=None):
            if path == "/book" and params["token_id"] == "90000110":
                return transport.get_json(path, params)
            return original(path, params)

        monkeypatch.setattr(api.clob, "get_json", read)
        later = "2026-10-26T13:00:00+00:00"
        monkeypatch.setattr(public, "utcnow", lambda: later)
        ids = [MID, "900002"]
        assert w.refresh(ids) == {"refreshed": ids, "failed": []}
        after = w.show(MID).snapshot
        assert after.snapshot_id != before.snapshot_id
        assert after.retrieved_at == later
        quote = after.quotes[0]
        assert quote.book_retrieved_at == AT
        assert quote.best_bid == before.quotes[0].best_bid
        assert "Public order book unavailable" in quote.warnings
        assert any("retained" in warning for warning in quote.warnings)
        assert quote.midpoint_retrieved_at == later
        assert w.snapshot_depth(before.snapshot_id).books[YES].bids
        books = w.snapshot_depth(after.snapshot_id).books
        assert books[YES] is None
        assert books[NO].retrieved_at == later
        assert w.show("900002").snapshot.quotes[0].book_retrieved_at == later
        attempts = store.all(
            "SELECT market_id,status FROM refresh_attempts ORDER BY attempt_id DESC LIMIT 2"
        )
        assert [(a["market_id"], a["status"]) for a in attempts] == [
            ("900002", "success"),
            (MID, "partial"),
        ]
        assert SENTINEL not in canonical(freeze(w, generated_at=later))
