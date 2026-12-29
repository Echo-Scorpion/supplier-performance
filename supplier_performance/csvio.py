"""Strict UTF-8 packet adapter with physical record spans."""

import csv
import io
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from .model import Line, Packet, Promise, Receipt

COLUMNS = {
    "lines.csv": ("line", "ordered", "qty", "state"),
    "promises.csv": ("line", "confirmed", "due"),
    "receipts.csv": ("receipt", "line", "qty", "arrived", "usable"),
}


@lru_cache(maxsize=2048)
def _date_value(text):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ValueError("Invalid date format")
    return date.fromisoformat(text)


def day(text: str, source="date") -> date:
    try:
        if isinstance(text, str):
            return _date_value(text)
    except ValueError:
        pass
    raise ValueError(f"{source} needs a valid YYYY-MM-DD date, got {text!r}")


def number(text: str, source="quantity") -> int:
    if text.isascii() and text.isdecimal():
        try:
            qty = int(text)
        except ValueError as exc:
            raise ValueError(f"{source} quantity exceeds the decimal conversion limit") from exc
        if qty > 0:
            return qty
    raise ValueError(f"{source} needs a positive integer quantity, got {text!r}")


def rows(data: bytes, name: str, fields: tuple[str, ...], mapping=None):
    try:
        stream = io.StringIO(data.decode("utf-8-sig"), newline="")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{name} invalid UTF-8 at byte {exc.start}") from exc
    reader = csv.reader(stream, strict=True)
    try:
        header = next(reader, None)
        if not header or any(not cell.strip() for cell in header) or len(set(header)) != len(header):
            raise ValueError(f"{name} needs unique nonblank headers")
        if mapping is not None and (
            not isinstance(mapping, dict) or any(not isinstance(v, str) for v in mapping.values())
        ):
            raise ValueError(f"Expected a header mapping object for {name}")
        mapping = mapping or {}
        if set(mapping) - set(fields):
            raise ValueError(f"Unknown column mapping for {name}")
        columns = [mapping.get(k, k) for k in fields]
        if sorted(header) != sorted(columns):
            raise ValueError(f"{name} expected columns {columns}, got {header}")
        indices = [header.index(c) for c in columns] if header != columns else None
        while True:
            start = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            src = f"{name}:{start}"
            if reader.line_num != start:
                src += f"-{reader.line_num}"
            if len(row) != len(header):
                raise ValueError(f"{src} expected {len(header)} columns, got {len(row)}")
            yield src, [row[i] for i in indices] if indices else row
    except csv.Error as exc:
        raise ValueError(f"{name}:{reader.line_num} malformed CSV ({exc})") from exc


def packet_from_bytes(files: dict[str, bytes], mapping=None) -> Packet:
    if mapping is not None and not isinstance(mapping, dict):
        raise ValueError("Column mappings must be a JSON object")
    mapping = mapping or {}
    if set(mapping) - set(COLUMNS):
        raise ValueError("Unknown file in column mapping")
    if set(files) != set(COLUMNS):
        raise ValueError(
            f"Packet needs exactly {sorted(COLUMNS)}. Differences: {sorted(set(files) ^ set(COLUMNS))}"
        )

    def read(name):
        return rows(files[name], name, COLUMNS[name], mapping.get(name))

    return Packet(
        tuple(
            Line(k, day(d, src), number(q, src), state, src)
            for src, (k, d, q, state) in read("lines.csv")
        ),
        tuple(Promise(k, day(c, src), day(d, src), src) for src, (k, c, d) in read("promises.csv")),
        tuple(
            Receipt(r, k, number(q, src), day(a, src), day(u, src) if u else None, src)
            for src, (r, k, q, a, u) in read("receipts.csv")
        ),
    )


def packet_files(directory) -> dict[str, bytes]:
    paths = {p.name: p for p in Path(directory).iterdir()}
    if set(paths) != set(COLUMNS):
        raise ValueError(
            f"Expected only {sorted(COLUMNS)}. Differences: {sorted(set(paths) ^ set(COLUMNS))}"
        )
    if any(not p.is_file() or p.is_symlink() for p in paths.values()):
        raise ValueError("Each input must be a regular file inside the packet")
    return {name: path.read_bytes() for name, path in paths.items()}


def load_packet(directory, *, mapping=None) -> Packet:
    return packet_from_bytes(packet_files(directory), mapping)
