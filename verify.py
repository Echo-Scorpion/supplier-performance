"""Check sample files or run a local implementation against them. Standard library only."""

import argparse
import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def invalid(number):
    raise ValueError(f"Invalid JSON number {number}")


def load(value):
    return json.loads(value, object_pairs_hook=unique, parse_constant=invalid)


def parse_file(path):
    if path.suffix == ".json":
        return load(path.read_text(encoding="utf-8-sig"))
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream, strict=True))
        if not rows or not all(rows[0]) or len(set(rows[0])) != len(rows[0]):
            raise ValueError(f"{path.name} needs unique nonblank headers")
        if any(len(row) != len(rows[0]) for row in rows):
            raise ValueError(f"Ragged CSV in {path.name}")
        return rows
    raise ValueError(f"Unexpected input {path.name}")


def compare(wanted, got, name="$"):
    """Object order is immaterial. Sequence, missing fields and scalar types matter."""
    if type(wanted) is not type(got):
        raise ValueError(f"{name} expected {type(wanted).__name__}, got {type(got).__name__}")
    if isinstance(wanted, dict):
        if wanted.keys() != got.keys():
            missing = sorted(wanted.keys() - got.keys())
            extra = sorted(got.keys() - wanted.keys())
            raise ValueError(f"{name} missing {missing}, unexpected {extra}")
        for key, value in wanted.items():
            compare(value, got[key], f"{name}.{key}")
    elif isinstance(wanted, list):
        if len(wanted) != len(got):
            raise ValueError(f"{name} expected {len(wanted)} entries, got {len(got)}")
        for i, (a, b) in enumerate(zip(wanted, got)):
            compare(a, b, f"{name}[{i}]")
    elif wanted != got:
        raise ValueError(f"{name} expected {wanted!r}, got {got!r}")


def run_case(command, files, expected):
    # The program gets a fresh copy of the inputs with no case name in its path.
    with tempfile.TemporaryDirectory(prefix="example ") as directory:
        for file in files:
            shutil.copyfile(file, Path(directory) / file.name)
        result = subprocess.run(
            [*command, directory], cwd=ROOT, capture_output=True, timeout=30, check=False
        )
        if result.returncode:
            detail = result.stderr.decode("utf-8", errors="replace")[:600]
            raise ValueError(f"Exit {result.returncode}. {detail}")
        compare(expected, load(result.stdout.decode("utf-8-sig")))
        actual = {p.name: p.read_bytes() for p in Path(directory).iterdir() if p.is_file()}
        if actual != {p.name: p.read_bytes() for p in files}:
            raise ValueError("Input files changed during the run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", metavar="CASE", help="Print a single expected answer")
    parser.add_argument(
        "--run", nargs=argparse.REMAINDER, help="Local CLI and arguments, last option"
    )
    opts = parser.parse_args()
    if opts.run == []:
        parser.error("Pass an executable after --run")
    if opts.show and opts.run:
        parser.error("Choose --show or --run")
    cases = {d.name: d for d in (ROOT / "examples").iterdir() if d.is_dir()}
    answers = {p.stem: p for p in (ROOT / "expected").glob("*.json")}
    if not cases or cases.keys() != answers.keys():
        parser.error("Each examples/<case> needs one expected/<case>.json")
    if opts.show and opts.show not in cases:
        parser.error("Unknown case. Available names: " + ", ".join(sorted(cases)))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    failures = 0
    for name, folder in sorted(cases.items()):
        if opts.show and opts.show != name:
            continue
        try:
            files = sorted(p for p in folder.iterdir() if p.is_file())
            if not files:
                raise ValueError("Empty case")
            for file in files:
                parse_file(file)
            expected = parse_file(answers[name])
            if not isinstance(expected, dict) or not expected:
                raise ValueError("Expected a nonempty result object")
            if opts.show:
                print(json.dumps(expected, ensure_ascii=False, indent=2))
                return 0
            if opts.run:
                run_case(opts.run, files, expected)
            print(("PASS " if opts.run else "READ ") + name)
        except (OSError, ValueError, csv.Error, subprocess.TimeoutExpired) as exc:
            print(f"FAIL {name} - {exc}", file=sys.stderr)
            failures += 1
    if opts.run:
        print(f"{len(cases) - failures}/{len(cases)} implementation cases matched.")
    else:
        print(
            f"{len(cases) - failures}/{len(cases)} case pairs readable. No implementation ran."
        )
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
