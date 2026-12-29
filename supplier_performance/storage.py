"""Immutable review packages and atomic local exports. No connection to the ERP."""

import hashlib
import json
import math
import os
from pathlib import Path


def parse_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r}")
            result[key] = value
        return result

    def reject(value):
        raise ValueError(f"Invalid JSON number {value!r}")

    def finite(token):
        number = float(token)
        if not math.isfinite(number):
            reject(token)
        return number

    return json.loads(data, object_pairs_hook=unique, parse_constant=reject, parse_float=finite)


def encode(value) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data: bytes) -> None:
    import tempfile

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def protect_paths(inputs, outputs):
    sources = [Path(p).resolve() for p in inputs if p is not None]
    seen = []
    for item in outputs:
        if item is None:
            continue
        original = Path(item)
        path = original.resolve()
        if original.is_symlink() or path.is_dir():
            raise ValueError(f"Output must be a regular file: {original.name}")
        for other in sources + seen:
            if (
                path == other
                or path.is_relative_to(other)
                or (path.exists() and other.exists() and path.samefile(other))
            ):
                raise ValueError(f"Keep inputs and output files separate: {original.name}")
        seen.append(path)


def make_snapshot(inputs, report, *, keep_bundle=True):
    """Stream the canonical envelope hash, reusing the same review bytes for output."""
    body = encode(report)
    parts = (b'{"inputs":', encode(inputs), b',"review":', body, b',"version":1}')
    digest = hashlib.sha256()
    for part in parts:
        digest.update(part)
    return digest.hexdigest(), b"".join(parts) if keep_bundle else None, body


def _connect(path, write=False):
    import sqlite3

    path = Path(path)
    populated = path.is_file() and path.stat().st_size > 0
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
    else:
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if (populated or tables) and (
            tables != {"snapshots"} or conn.execute("PRAGMA application_id").fetchone()[0] != 0x53555050
        ):
            raise ValueError("Choose a dedicated supplier review archive")
        if write:
            conn.execute("PRAGMA application_id = 0x53555050")
            conn.execute("""CREATE TABLE IF NOT EXISTS snapshots (
                id TEXT PRIMARY KEY, recorded TEXT DEFAULT CURRENT_TIMESTAMP,
                bundle BLOB NOT NULL)""")
        return conn
    except BaseException:
        conn.close()
        raise


def save_snapshot(path, key, payload):
    if fingerprint(payload) != key:
        raise ValueError("Snapshot integrity check failed")
    conn = _connect(path, write=True)
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO snapshots(id, bundle) VALUES (?, ?)", (key, payload))
            if conn.execute("SELECT bundle FROM snapshots WHERE id=?", (key,)).fetchone()[0] != payload:
                raise ValueError("Snapshot integrity mismatch on retry")
    finally:
        conn.close()


def list_snapshots(path):
    conn = _connect(path)
    try:
        return [
            {"snapshot": key, "recorded_utc": stamp, "bytes": size}
            for key, stamp, size in conn.execute(
                "SELECT id, recorded, length(bundle) FROM snapshots ORDER BY rowid"
            )
        ]
    finally:
        conn.close()


def read_snapshot(path, key):
    conn = _connect(path)
    try:
        match = conn.execute("SELECT bundle FROM snapshots WHERE id=?", (key,)).fetchone()
    finally:
        conn.close()
    if not match:
        raise ValueError(f"Unknown snapshot {key!r}")
    if not isinstance(match[0], bytes) or fingerprint(match[0]) != key:
        raise ValueError("Snapshot integrity check failed")
    saved = parse_json(match[0])
    if saved["version"] != 1:
        raise ValueError("Unknown archive version")
    return saved


def differences(previous, current, previous_id):
    def changed(a, b):
        return {
            k: {"before": a.get(k), "after": b.get(k)}
            for k in sorted(a.keys() | b.keys())
            if k not in a or k not in b or a[k] != b[k]
        }

    result = {"previous": previous_id}
    for table, name in (("lines", "line"), ("jobs", "job")):
        a = {r[name]: r for r in previous.get(table, [])}
        b = {r[name]: r for r in current.get(table, [])}
        result[table] = [
            {name: k, "fields": changed(a.get(k, {}), b.get(k, {}))}
            for k in sorted(a.keys() | b.keys())
            if a.get(k) != b.get(k)
        ]
    result["summary"] = changed(
        *({k: v for k, v in x.items() if k not in {"lines", "jobs"}} for x in (previous, current))
    )
    return result
