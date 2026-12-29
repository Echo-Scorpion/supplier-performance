"""Independent checks through the same boundary as the supplied harness."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ContractTest(unittest.TestCase):
    def test_csv_review_does_not_require_archive_or_forecast_modules(self):
        code = """
import sys
from supplier_performance.cli import main
assert main(["examples/01-moved-promise"]) == 0
extra = {"sqlite3","supplier_performance.estimation","supplier_performance.ledger",
         "supplier_performance.handoff","zoneinfo","supplier_performance.options"}
assert not (extra & sys.modules.keys()), sorted(extra & sys.modules.keys())
from supplier_performance import evaluate, Strategy, forecast, replay, validate_handoff
assert all(callable(x) for x in (evaluate, Strategy, forecast, replay, validate_handoff))
"""
        result = subprocess.run([sys.executable, "-B", "-S", "-c", code], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(result.stdout)["met_frozen"], 1)

    def test_moved_promise(self):
        name = "01-moved-promise"
        result = subprocess.run(
            [sys.executable, "app.py", str(ROOT / "examples" / name)],
            cwd=ROOT,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        actual = json.loads(result.stdout)
        expected = json.loads((ROOT / "expected" / (name + ".json")).read_bytes())
        self.assertEqual(expected, actual)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("```json\n" + result.stdout.decode().strip() + "\n```", readme)
        self.assertIs(actual["lines"][0]["met_original"], False)
        self.assertIs(actual["lines"][0]["met_frozen"], True)
