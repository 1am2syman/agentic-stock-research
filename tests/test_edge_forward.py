"""Forward paper snapshot integrity and concurrency checks."""

import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import pytest

from dse_ai_trading.research.edge.forward import read_chain, record

PROTOCOL = "a" * 64


def _record(root, day, candidates=None, protocol=PROTOCOL):
    return record(
        root,
        day,
        protocol,
        candidates if candidates is not None else [{"ticker": "AAA"}],
        [{"qty": 4}],
    )


def test_chain_checksum_and_idempotent_repeat(tmp_path):
    first = _record(tmp_path, "2024-01-02")
    original = first.read_bytes()
    assert _record(tmp_path, "2024-01-02") == first
    assert first.read_bytes() == original
    second = _record(tmp_path, "2024-01-03", [{"ticker": "BBB"}, {"ticker": "AAA"}])
    chain = read_chain(tmp_path)
    assert second.name == "2024-01-03.json"
    assert chain[0]["previous_checksum"] is None
    assert chain[1]["previous_checksum"] == chain[0]["checksum"]
    body = {key: value for key, value in chain[0].items() if key != "checksum"}
    canonical = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    assert chain[0]["checksum"] == hashlib.sha256(canonical).hexdigest()
    assert [x["ticker"] for x in chain[1]["candidates"]] == ["BBB", "AAA"]


def test_reject_changes_older_dates_and_protocol_change(tmp_path):
    path = _record(tmp_path, "2024-01-02")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="different"):
        _record(tmp_path, "2024-01-02", [{"ticker": "BBB"}])
    with pytest.raises(ValueError, match="older"):
        _record(tmp_path, "2024-01-01")
    with pytest.raises(ValueError, match="protocol"):
        _record(tmp_path, "2024-01-03", protocol="b" * 64)
    assert path.read_bytes() == before and len(read_chain(tmp_path)) == 1


@pytest.mark.parametrize(
    "day", ["20240102", "2024-02-30", "../2024-01-02", "9999-12-31"]
)
def test_invalid_date_is_rejected(tmp_path, day):
    with pytest.raises(ValueError):
        _record(tmp_path, day)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "candidates",
    [
        [{"x": float("nan")}],
        [{"x": float("inf")}],
        [{"x": (1, 2)}],
        [{1: "bad"}],
        ["not an object"],
    ],
)
def test_non_json_native_values_rejected(tmp_path, candidates):
    with pytest.raises(ValueError, match="JSON-native"):
        _record(tmp_path, "2024-01-02", candidates)
    assert not list(tmp_path.iterdir())


def test_invalid_protocol_and_empty_chain(tmp_path):
    assert read_chain(tmp_path / "absent") == []
    with pytest.raises(ValueError, match="protocol"):
        _record(tmp_path, "2024-01-02", protocol="A" * 64)


@pytest.mark.parametrize(
    "corruption", ["data", "checksum", "filename", "unexpected", "duplicate", "link"]
)
def test_corrupt_chain_fails_closed_for_read_and_write(tmp_path, corruption):
    first = _record(tmp_path, "2024-01-02")
    second = _record(tmp_path, "2024-01-03")
    if corruption == "data":
        item = json.loads(first.read_text())
        item["positions"][0]["qty"] = 999
        first.write_text(json.dumps(item))
    elif corruption == "checksum":
        first.write_text("{bad json")
    elif corruption == "filename":
        first.rename(tmp_path / "2024-01-01.json")
    elif corruption == "unexpected":
        (tmp_path / "stray.tmp").write_text("interrupted")
    elif corruption == "duplicate":
        first.write_text('{"date":"2024-01-02","date":"2024-01-02"}')
    else:
        item = json.loads(second.read_text())
        item["previous_checksum"] = None
        body = {key: value for key, value in item.items() if key != "checksum"}
        item["checksum"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        second.write_text(json.dumps(item))
    with pytest.raises(ValueError):
        read_chain(tmp_path)
    with pytest.raises(ValueError):
        _record(tmp_path, "2024-01-04")


def _concurrent_write(root, candidate):
    try:
        _record(root, "2024-01-02", [{"ticker": candidate}])
        return "ok"
    except ValueError:
        return "conflict"


def test_concurrent_conflicting_writers_never_overwrite(tmp_path):
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(_concurrent_write, [tmp_path] * 4, ["A", "B", "C", "D"])
        )
    assert results.count("ok") == 1 and results.count("conflict") == 3
    chain = read_chain(tmp_path)
    assert len(chain) == 1 and chain[0]["candidates"][0]["ticker"] in "ABCD"
    assert [p.name for p in tmp_path.iterdir()] == ["2024-01-02.json"]


def test_future_date_rejected(tmp_path):
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    with pytest.raises(ValueError, match="future"):
        _record(tmp_path, tomorrow)
