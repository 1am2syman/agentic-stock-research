"""Local, checksum-linked snapshots of completed paper trading sessions.

The caller determines whether a session has completed. Files are never rewritten;
checksums detect accidental changes but are not signatures against an attacker
who can rewrite the entire chain. Cooperating local readers and writers lock the
snapshot directory using POSIX flock.
"""

import fcntl
import hashlib
import json
import math
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import date as calendar_date
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

_FIELDS = {
    "date",
    "protocol",
    "candidates",
    "positions",
    "previous_checksum",
    "checksum",
}
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _date(value):
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        parsed = calendar_date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("invalid session date") from exc
    if parsed > datetime.now(ZoneInfo("Asia/Dhaka")).date():
        raise ValueError("session date is in the future")
    return parsed


def _native(value):
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if type(value) is list:
        return all(_native(item) for item in value)
    if type(value) is dict:
        return all(type(key) is str and _native(item) for key, item in value.items())
    return False


def _validate_payload(date, protocol, candidates, positions):
    _date(date)
    if not isinstance(protocol, str) or not _HASH.fullmatch(protocol):
        raise ValueError("protocol must be a lowercase SHA256 hex digest")
    for items in (candidates, positions):
        if (
            type(items) is not list
            or not all(type(item) is dict for item in items)
            or not _native(items)
        ):
            raise ValueError(
                "candidates and positions must be lists of JSON-native objects"
            )


def _canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _checksum(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


@contextmanager
def _locked(root, exclusive):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield fd
    finally:
        os.close(fd)


def _read(root):
    chain = []
    previous = None
    protocol = None
    for path in sorted(root.iterdir()):
        if (
            path.is_symlink()
            or not path.is_file()
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", path.name)
        ):
            raise ValueError(f"invalid snapshot file: {path.name}")
        try:
            item = json.loads(
                path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
            )
            if type(item) is not dict or set(item) != _FIELDS:
                raise ValueError("invalid snapshot fields")
            _validate_payload(
                item["date"], item["protocol"], item["candidates"], item["positions"]
            )
            if path.name != f"{item['date']}.json":
                raise ValueError("snapshot date does not match filename")
            if item["previous_checksum"] != previous or (
                protocol is not None and item["protocol"] != protocol
            ):
                raise ValueError("broken chain or protocol")
            body = {key: value for key, value in item.items() if key != "checksum"}
            if item["checksum"] != _checksum(body):
                raise ValueError("checksum mismatch")
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
            raise ValueError(f"invalid snapshot {path.name}: {exc}") from exc
        chain.append(item)
        previous, protocol = item["checksum"], item["protocol"]
    return chain


def read_chain(root: Path) -> list[dict]:
    """Read and verify every snapshot, failing closed on invalid directory entries."""
    root = Path(root)
    if not root.exists():
        return []
    with _locked(root, False):
        return _read(root)


def record(
    root: Path, date: str, protocol: str, candidates: list[dict], positions: list[dict]
) -> Path:
    """Append one snapshot or return the existing path for an identical repeat.

    Dates are Dhaka calendar dates no later than today; the caller supplies only
    completed sessions. The genesis previous_checksum is null. JSON arrays keep
    their order. Cooperating writers are serialized across the full transaction.
    """
    _validate_payload(date, protocol, candidates, positions)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with _locked(root, True) as directory_fd:
        chain = _read(root)
        path = root / f"{date}.json"
        if chain:
            last = chain[-1]
            if protocol != last["protocol"]:
                raise ValueError("protocol does not match chain")
            if date < last["date"]:
                raise ValueError("cannot record an older session")
            if date == last["date"]:
                if _canonical([candidates, positions]) == _canonical(
                    [last["candidates"], last["positions"]]
                ):
                    return path
                raise ValueError("snapshot already exists with different contents")
        body = {
            "date": date,
            "protocol": protocol,
            "candidates": candidates,
            "positions": positions,
            "previous_checksum": chain[-1]["checksum"] if chain else None,
        }
        snapshot = {**body, "checksum": _checksum(body)}
        payload = _canonical(snapshot) + b"\n"
        fd, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=root)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(temporary, path)
            os.unlink(temporary)
            os.fsync(directory_fd)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return path
