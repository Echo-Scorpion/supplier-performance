import argparse
import json
import sys
from pathlib import Path

from . import InvalidPacket
from .reporting import reconciliation_table, render_serialized
from .storage import (
    atomic_write,
    differences,
    encode,
    list_snapshots,
    make_snapshot,
    parse_json,
    protect_paths,
    read_snapshot,
    save_snapshot,
)
from .workflow import capture, snapshot_report, wire_result


def _json_file(path):
    if path is None:
        return None
    obj = parse_json(path.read_bytes())
    if not isinstance(obj, dict):
        raise ValueError(f"{path.name} needs a JSON object")
    return obj


def _run(args):
    for option, key in (("--compare", args.compare), ("--replay", args.replay)):
        if key is not None and not key.strip():
            raise ValueError(f"{option} requires a nonempty snapshot ID")
    sources = [args.packet, args.mapping, args.options, args.requests, args.history]
    details = [*sources, args.as_of, args.known_at]
    if (args.replay or args.list or args.compare) and not args.archive:
        raise ValueError("--list, --replay and --compare require --archive")
    if args.list:
        if any(
            (
                *details,
                args.replay,
                args.compare,
                args.evaluate,
                args.evidence,
                args.report,
                args.table,
                args.handoff,
            )
        ):
            raise ValueError("Use --list with --archive alone")
        return list_snapshots(args.archive)
    protect_paths(
        [*sources, args.evaluate], [args.archive, args.evidence, args.report, args.table, args.handoff]
    )
    if args.replay:
        if any((*details, args.evaluate)):
            raise ValueError("--replay uses only archived evidence")
        saved = read_snapshot(args.archive, args.replay)
        inputs = saved["inputs"]
        report = snapshot_report(inputs)
        body = encode(report)
        if encode(saved["review"]) != body:
            raise ValueError(
                "Archived decisions differ from current calculations. Review the policy version."
            )
        key = args.replay
    else:
        if args.evaluate:
            if any(details):
                raise ValueError("--evaluate takes a history file alone")
            inputs = {"kind": "history-v1", "packet": _json_file(args.evaluate)}
        elif not args.packet:
            raise ValueError("Supply a packet directory or a supply-v1 JSON file")
        else:
            inputs = capture(
                args.packet,
                as_of=args.as_of,
                known_at=args.known_at,
                mapping=_json_file(args.mapping),
                options=_json_file(args.options),
                requests=_json_file(args.requests),
                history=_json_file(args.history),
            )
        report = snapshot_report(inputs)
        if not any((args.archive, args.evidence, args.report, args.table, args.handoff)):
            return wire_result(report)
        key, bundle, body = make_snapshot(inputs, report, keep_bundle=bool(args.archive))
    if args.compare:
        original = read_snapshot(args.archive, args.compare)
        previous = original["review"]
        if previous["schema"] == report["schema"] == "review-v1":
            report["changes"] = differences(previous, report, args.compare)
        elif previous["schema"] == report["schema"] == "evaluation-v1":
            from .evaluation import check_issue

            check = check_issue(original["inputs"]["packet"], previous, inputs["packet"], report)
            report["issue_check"] = {"snapshot": args.compare, **check}
        else:
            raise ValueError("Compare two release reviews or two frozen evaluations")
        body = encode(report)
    output = {**report, "snapshot": key}
    exports = []
    if args.evidence or args.report:
        serialized = body[:-1] + b',"snapshot":' + encode(key) + b"}"
    if args.evidence:
        exports.append((args.evidence, serialized + b"\n"))
    if args.report:
        exports.append((args.report, render_serialized(report["schema"], serialized)))
    if args.table:
        exports.append((args.table, reconciliation_table(output)))
    if args.handoff:
        from .handoff import planner_handoff

        exports.append((args.handoff, encode(planner_handoff(output)) + b"\n"))
    if args.archive and not args.replay:
        save_snapshot(args.archive, key, bundle)
        print(f"Verified snapshot {key}", file=sys.stderr)
    for path, data in exports:
        atomic_write(path, data)
    return wire_result(report)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review supplier commitments offline.")
    parser.add_argument("packet", nargs="?", type=Path, help="CSV directory or supply-v1 JSON file")
    parser.add_argument("--as-of", help="End of CSV day or timestamp with offset for event replay")
    parser.add_argument("--known-at", help="Explicit knowledge timestamp for restatement")
    parser.add_argument("--mapping", type=Path, help="Canonical to source CSV header mapping")
    parser.add_argument("--options", type=Path, help="Compare an options-v1 scenario")
    parser.add_argument("--requests", type=Path, help="Assess thresholds from requests-v1")
    parser.add_argument("--history", type=Path, help="Earlier observations for requested quantities")
    parser.add_argument(
        "--evaluate", type=Path, help="Rolling or frozen holdout on a history-v1 JSON file"
    )
    parser.add_argument("--evidence", type=Path, help="Export a detailed review JSON file")
    parser.add_argument("--report", type=Path, help="Save an offline HTML report")
    parser.add_argument("--table", type=Path, help="Export a release reconciliation CSV")
    parser.add_argument("--handoff", type=Path, help="Export a checked availability-v1 planner read")
    parser.add_argument("--archive", type=Path, help="Local SQLite evidence archive")
    parser.add_argument("--list", action="store_true", help="List immutable snapshot IDs")
    parser.add_argument("--replay", help="Recompute an archived snapshot by ID")
    parser.add_argument(
        "--compare", help="Compare reviews or check frozen predictions against an issue snapshot"
    )
    args = parser.parse_args(argv)
    archive_errors = ()
    if args.archive is not None:
        import sqlite3

        archive_errors = (sqlite3.Error,)
    try:
        result = _run(args)
    except InvalidPacket as error:
        result = error.as_dict()
        print(error, file=sys.stderr)
    except (
        OSError,
        ValueError,
        *archive_errors,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
    ) as error:
        print(error, file=sys.stderr)
        return 2
    print(json.dumps(result, allow_nan=False))
    return 0
