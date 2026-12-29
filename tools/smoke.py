"""Install the local wheel in a fresh environment and follow the shipped user journey."""

import argparse
import json
import os
import subprocess
import sys
import venv
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from release import ROOT, inspect_source, inspect_wheel


def check(condition, detail):
    if not condition:
        raise AssertionError(detail)


def run(directory, source_tests=False):
    env = {
        **os.environ,
        "PIP_NO_INDEX": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for k in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(k, None)
    (wheel,) = Path(directory).resolve().glob("supplier_performance-*-py3-none-any.whl")
    (archive,) = Path(directory).resolve().glob("supplier_performance-*.tar.gz")
    inspect_wheel(wheel)
    with TemporaryDirectory(prefix="isolated buyer ") as folder:
        root = Path(folder).resolve()
        source = inspect_source(archive, root / "source")
        if source_tests:
            subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover"], env=env, cwd=source, check=True
            )
        home = root / "independent"
        venv.EnvBuilder(with_pip=False).create(home)
        scripts = home / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        executable = scripts / (
            "supplier-performance.exe" if os.name == "nt" else "supplier-performance"
        )
        data = home / "share" / "supplier-performance"
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "pip",
                "--python",
                python,
                "install",
                "--no-index",
                "--no-deps",
                "--no-compile",
                wheel,
            ],
            cwd=root,
            env=env,
            check=True,
        )
        print("Testing the installed application on", sys.version.split()[0], flush=True)
        subprocess.run(
            [sys.executable, "-B", source / "verify.py", "--run", executable],
            cwd=root,
            env=env,
            check=True,
        )

        def invoke(*args):
            p = subprocess.run([executable, *args], cwd=root, env=env, check=True, capture_output=True)
            return json.loads(p.stdout)

        def read(path):
            return json.loads(path.read_bytes())

        packet = data / "examples" / "01-moved-promise"
        caller = """
from pathlib import Path
import sys
import supplier_performance as sp
assert Path(sp.__file__).is_relative_to(Path(sys.prefix))
packet=sp.load_packet(sys.argv[1])
view=sp.analyze(packet,policy="promise-v1")
decision=view.explain("P1")
assert decision.met_original is False and decision.met_frozen is True
assert decision.first_usable.isoformat()=="2027-01-05"
assert decision.clearance_day(8).isoformat()=="2027-01-11"
cut=sp.snapshot_report(sp.capture(sys.argv[1],as_of="2027-01-09"))
need=sp.forecast(cut,line="P1",required_qty=8,need_by="2027-01-09")
assert need["pending_clearance"]==2 and need["free"] is None
print("Independent library caller passed.")
"""
        subprocess.run([python, "-I", "-B", "-c", caller, packet], cwd=root, env=env, check=True)
        check(invoke(packet) == read(data / "01-moved-promise.json"), "Packaged example")
        db = root / "releases.db"
        out = root / "evidence.json"
        report = root / "review.html"
        table = root / "reconciliation.csv"
        export = ["--archive", db, "--evidence", out, "--report", report, "--table", table]
        invoke(packet, "--as-of", "2027-01-09", "--requests", data / "moved-requests.json", *export)
        original = read(out)
        check(original["lines"][0]["forecasts"][0]["pending_clearance"] == 2, "Threshold shortage")
        snapshot = original["snapshot"]
        saved = [path.read_bytes() for path in (out, report, table)]
        result = invoke(source / "examples" / "06-duplicate-receipt", *export)
        check(result["code"] == "duplicate_receipt", "Documented duplicate")
        check(
            saved == [path.read_bytes() for path in (out, report, table)],
            "Invalid import changed an export",
        )
        invoke(packet, "--as-of", "2027-01-11", "--compare", snapshot, *export)
        check(read(out)["changes"]["lines"][0]["fields"]["cleared"]["after"] == 10, "Review changes")
        invoke("--replay", snapshot, *export)
        check(saved == [path.read_bytes() for path in (out, report, table)], "Recovered output differs")
        print("Recovered HTML SHA-256", sha256(saved[1]).hexdigest(), flush=True)

        scenarios = source / "scenarios"
        handoff = root / "planner.json"
        invoke(
            data / "pack-and-hold.json",
            "--requests",
            scenarios / "planning-requests.json",
            "--handoff",
            handoff,
            *export,
        )
        planner = read(out)
        check(read(handoff)["snapshot"] == planner["snapshot"], "Planner snapshot")
        check(read(handoff)["jobs"][1]["short"] == 1, "Independent handoff shortage")
        press = next(j for j in planner["jobs"] if j["job"] == "Press")
        check(press["short"] == 1 and press["material_ready"] is False, "Station evidence")
        invoke(
            scenarios / "competing-jobs.json", "--options", scenarios / "compare-options.json", *export
        )
        options = read(out)["options"]
        check(options["options"][2]["new_shortages"] == ["44"], "Cross-plant displacement")

        history = root / "history.json"
        subprocess.run(
            [
                sys.executable,
                "-B",
                source / "tools" / "generate_history.py",
                history,
                "--with-thresholds",
            ],
            env=env,
            cwd=root,
            check=True,
        )
        invoke(
            scenarios / "quantity-review.json",
            "--requests",
            scenarios / "quantity-requests.json",
            "--options",
            scenarios / "quality-options.json",
            "--history",
            history,
            *export,
        )
        check(read(out)["options"]["review_first"] == "Check inspection capacity", "Inspection scenario")
        example = """
from datetime import timedelta
from pathlib import Path
from statistics import median_low
import json, sys
from supplier_performance import Projection, Strategy, capture, forecast, snapshot_report
def inspection_only(query, cohort):
    if query.arrival is None or any(row.usable is None for row in cohort):
        return None
    delay = median_low((row.usable - row.arrival).days for row in cohort)
    estimate = query.arrival + timedelta(days=delay)
    if estimate <= (query.closed_through or query.decision):
        return None
    return Projection(estimate)
strategy = Strategy("inspection-median-v1", inspection_only)
history = json.loads(Path(sys.argv[1]).read_bytes())
snapshot = snapshot_report(capture(sys.argv[2]))
result = forecast(snapshot, line="Threshold", required_qty=30, need_by="2027-01-06",
                  history=history["rows"], strategy=strategy)
assert result["p50"] == "2027-01-06" and result["p90"] is None
assert result["short_free"] == 10 and result["strategy"] == strategy.name
print("Installed strategy and quantity example passed.")
"""
        subprocess.run(
            [python, "-I", "-B", "-c", example, history, scenarios / "quantity-review.json"],
            cwd=root,
            env=env,
            check=True,
        )
        forecast = ["--archive", db, "--evidence", out, "--report", report]
        result = invoke("--evaluate", history, *forecast)
        check(result["holdout"] == 268 and result["combined"]["matched"] == 244, "Evaluation holdout")
        check(result["combined"]["best_control"] == "season_revision", "Fair historical control")
        check(
            result["combined"]["models"]["cohort"]["mae"] == 224 / 244
            and result["combined"]["models"]["challenger"]["mae"] == 225 / 244
            and result["combined"]["models"]["season_revision"]["mae"] == 224 / 244
            and result["combined"]["p90_covered"] == 239
            and result["target_pass"] is False,
            "Paired controls and raw coverage",
        )
        frozen = report.read_bytes()
        forecast_id = read(out)["snapshot"]
        history.unlink()
        invoke("--replay", forecast_id, *forecast)
        check(report.read_bytes() == frozen, "Forecast changed on archive replay")
        print("Evaluation HTML SHA-256", sha256(frozen).hexdigest(), flush=True)
        print("Installed review, recovery, comparison and planner handoff passed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--source-tests", action="store_true")
    args = parser.parse_args()
    run(args.dist, args.source_tests)
