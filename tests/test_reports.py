import csv
import io
import json
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from supplier_performance.cli import main
from tests.test_planning import moved

ROOT = Path(__file__).resolve().parents[1]


class ReportTest(unittest.TestCase):
    def test_snapshot_knowledge_cutoff_travels_with_spreadsheet_inventory(self):
        from supplier_performance.reporting import reconciliation_table
        from tests.test_ledger import fixture, project

        def row(view):
            text = reconciliation_table(view).decode("utf-8-sig")
            return next(csv.DictReader(io.StringIO(text)))

        before = row(project(fixture(), known_at="2027-01-19T08:35-05:00"))
        current = row(project(fixture()))
        self.assertEqual(before["as_of"], current["as_of"])
        self.assertEqual((before["free"], before["reserved"]), ("36", "0"))
        self.assertEqual((current["free"], current["reserved"]), ("24", "12"))
        self.assertEqual(before["known_at"], "2027-01-19T13:35:00+00:00")
        self.assertEqual(current["known_at"], current["as_of"])
        self.assertEqual(row(moved())["known_at"], "")

    def test_report_contains_no_remote_resources_or_markup_from_inputs(self):
        from supplier_performance.reporting import render_report

        review = moved()
        value = '</script><img src=x onerror="bad()"> & \u2028 <tr>'
        review["lines"][0]["line"] = value
        html = render_report(review).decode("utf-8")
        self.assertNotIn(value, html)
        self.assertNotIn("<img", html)
        self.assertNotRegex(html, '(?:src|href)="https?://')
        self.assertIn("connect-src 'none'", html)
        data = re.search('<script id="payload" type="application/json">(.*?)</script>', html)
        self.assertEqual(json.loads(data[1]), review)
        self.assertEqual(render_report(review).decode("utf-8"), html)

    def test_reconciliation_table_retains_counts_and_escapes_formulas(self):
        from supplier_performance.reporting import reconciliation_table

        review = moved()
        review["lines"][0]["line"] = "  =1+1"
        data = reconciliation_table(review).decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(data)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["line"], "'  =1+1")
        self.assertEqual(rows[0]["ordered_qty"], "10")
        self.assertEqual(rows[0]["original_count"], "0")
        self.assertEqual(rows[0]["frozen_count"], "1")
        self.assertEqual(rows[0]["scored_lines"], "1")
        self.assertEqual(rows[0]["complete_usable"], "")
        self.assertEqual(rows[0]["free"], "")

    def test_end_to_end_review_archive_and_retry(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            db, html = root / "db.sqlite", root / "Review & delivery.html"
            table, evidence = root / "decision.csv", root / "evidence.json"
            common = [
                "--archive",
                str(db),
                "--table",
                str(table),
                "--evidence",
                str(evidence),
                "--report",
                str(html),
            ]
            stream = io.StringIO()
            with redirect_stderr(io.StringIO()), redirect_stdout(stream):
                self.assertEqual(main([str(ROOT / "examples/01-moved-promise"), *common]), 0)
            self.assertEqual(
                json.loads(stream.getvalue()),
                json.loads((ROOT / "expected/01-moved-promise.json").read_bytes()),
            )
            before = [p.read_bytes() for p in (table, evidence, html)]
            snapshot = json.loads(before[1])["snapshot"]
            self.assertIn(snapshot.encode(), before[2])
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(main([str(ROOT / "examples/04-clearance-too-early"), *common]), 0)
                self.assertEqual(before, [p.read_bytes() for p in (table, evidence, html)])
                self.assertEqual(main(["--replay", snapshot, *common]), 0)
                self.assertEqual(main(["--replay", snapshot, *common, "--report", str(db)]), 2)
                self.assertEqual(before, [p.read_bytes() for p in (table, evidence, html)])
