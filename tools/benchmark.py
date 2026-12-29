"""Measure real cold CLI runs from packet import to a durable, self-contained report."""

import argparse
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def fixture(folder, n):
    folder.mkdir()
    with (
        (folder / "lines.csv").open("w", encoding="utf-8", newline="") as orders,
        (folder / "promises.csv").open("w", encoding="utf-8", newline="") as commitments,
        (folder / "receipts.csv").open("w", encoding="utf-8", newline="") as lots,
    ):
        orders.write("line,ordered,qty,state\n")
        commitments.write("line,confirmed,due\n")
        lots.write("receipt,line,qty,arrived,usable\n")
        for i in range(n):
            key = f"L-{i:06d}"
            orders.write(f"{key},2027-01-01,10,active\n")
            commitments.write(f"{key},2027-01-01,2027-01-07\n{key},2027-01-03,2027-01-09\n")
            lots.write(f"A{i},{key},6,2027-01-05,2027-01-05\n")
            if i % 10 != 0:
                clearance = "" if i % 10 == 1 else "2027-01-11"
                lots.write(f"B{i},{key},4,2027-01-09,{clearance}\n")


def run(n=10000, repeats=3):
    if n <= 0 or repeats <= 0:
        raise ValueError("Count and repetitions must be positive")
    elapsed = []
    checksums = set()
    with TemporaryDirectory(prefix="supply review ") as root:
        packet, output = Path(root) / "orders", Path(root) / "review.html"
        fixture(packet, n)
        cmd = [
            sys.executable,
            "-B",
            str(ROOT / "app.py"),
            str(packet),
            "--as-of",
            "2027-01-15",
            "--report",
            str(output),
        ]
        for turn in range(repeats):
            start = perf_counter()
            call = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, cwd=root
            )
            elapsed.append(perf_counter() - start)
            if call.returncode:
                raise RuntimeError(call.stderr.decode(errors="replace"))
            result = json.loads(call.stdout)
            scored = n - (n + 9) // 10
            if (
                len(result["lines"]) != n
                or result["met_original"] != 0
                or result["met_frozen"] != scored
                or result["scored_lines"] != scored
            ):
                raise AssertionError("Incorrect release counts")
            digest = sha256()
            with output.open("rb") as file:
                while chunk := file.read(1024 * 1024):
                    digest.update(chunk)
            checksums.add(digest.hexdigest())
            print(f"Run {turn + 1} of {repeats} took {elapsed[-1]:.3f} s", file=sys.stderr, flush=True)
        if len(checksums) != 1:
            raise AssertionError("HTML changed on repeated import")
        return {
            "python": sys.version.split()[0],
            "releases": n,
            "scored": scored,
            "html_bytes": output.stat().st_size,
            "stdout_bytes": len(call.stdout),
            "sha256": checksums.pop(),
            "seconds": elapsed,
            "median_seconds": median(elapsed),
            "min_seconds": min(elapsed),
            "max_seconds": max(elapsed),
            "target": 5.0,
            "meets_median_target": n == 10000 and median(elapsed) <= 5.0,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(run(args.count, args.runs), indent=2))
