"""One review boundary for CLI, library users and historical replay."""

from copy import deepcopy
from pathlib import Path

from .csvio import day, packet_files, packet_from_bytes
from .evidence import evidence
from .model import analyze
from .storage import parse_json


def _decode(value, name):
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{name} invalid UTF-8 at byte {exc.start}") from exc


def capture(
    source, *, as_of=None, known_at=None, mapping=None, options=None, requests=None, history=None
):
    path = Path(source)
    if path.is_dir():
        if known_at is not None or options is not None:
            raise ValueError("Known-at times and planning options require supply-v1 evidence")
        packet = {k: _decode(v, k) for k, v in packet_files(path).items()}
        kind = "csv"
    else:
        if mapping is not None:
            raise ValueError("Column mappings apply only to CSV packets")
        packet = _decode(path.read_bytes(), path.name)
        kind = "supply-v1"
    if history is not None and requests is None:
        raise ValueError("Provide --requests with --history, or use --evaluate")
    inputs = {
        "kind": kind,
        "packet": packet,
        "as_of": as_of,
        "known_at": known_at,
        "mapping": mapping,
        "options": options,
    }
    if requests is not None:
        inputs.update(requests=requests, history=history)
    # Callers often reuse an in-memory policy, mapping or scenario between reviews.
    return deepcopy(inputs)


def snapshot_report(inputs):
    if inputs["kind"] == "history-v1":
        from .evaluation import evaluate

        return evaluate(inputs["packet"])
    result = _review(inputs)
    if inputs.get("requests") is not None:
        from .planning import attach_requests

        result = attach_requests(result, inputs["requests"], inputs.get("history"))
    return result


def _review(inputs):
    as_of = inputs.get("as_of")
    if inputs["kind"] == "csv":
        packet = packet_from_bytes(
            {k: s.encode("utf-8") for k, s in inputs["packet"].items()}, inputs.get("mapping")
        )
        result = evidence(analyze(packet, as_of=day(as_of) if as_of is not None else None))
        result["basis"] = "event dates, supplied cancellation state"
        return result
    if inputs["kind"] != "supply-v1":
        raise ValueError("Unknown input version")
    from .ledger import replay

    doc = parse_json(inputs["packet"].encode("utf-8"))
    result = replay(doc, as_of=as_of, known_at=inputs.get("known_at"))
    if inputs.get("options") is not None:
        from .options import compare_options

        result["options"] = compare_options(result, doc["plants"], inputs["options"])
    return result


def wire_result(review):
    if review["schema"] == "evaluation-v1":
        return {k: v for k, v in review.items() if k not in ("records", "calibration_records")}
    fields = (
        "line",
        "first_usable_days",
        "complete_receipt_days",
        "complete_usable_days",
        "original_due",
        "frozen_due",
        "met_original",
        "met_frozen",
        "excluded",
    )
    return {
        "status": "ok",
        **{key: review[key] for key in ("met_original", "met_frozen", "scored_lines")},
        "lines": [{field: item[field] for field in fields} for item in review["lines"]],
    }
