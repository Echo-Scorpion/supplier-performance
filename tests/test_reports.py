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
    def test_empty_snapshot_arguments_cannot_silently_bypass_an_archive_check(self):
        from supplier_performance.storage import list_snapshots
        from tests.test_evaluation import frozen, release
        from tests.test_forecast import sample

        with TemporaryDirectory() as folder:
            root = Path(folder)
            db, out, source = root / "review.db", root / "review.json", root / "history.json"
            options = ["--evaluate", str(source), "--archive", str(db), "--evidence", str(out)]
            source.write_text(json.dumps(frozen(sample())), encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(options), 0)
            saved = out.read_bytes(), list_snapshots(db)
            source.write_text(json.dumps(frozen(sample() + [release("later", 2, 3)])), encoding="utf-8")
            for flag in ("--compare=", "--replay=", "--compare=  ", "--replay=  "):
                errors = io.StringIO()
                with self.subTest(flag=flag), redirect_stdout(io.StringIO()), redirect_stderr(errors):
                    self.assertEqual(main([*options, flag]), 2)
                    self.assertIn("nonempty snapshot ID", errors.getvalue())
                    self.assertEqual((out.read_bytes(), list_snapshots(db)), saved)

    def test_archive_checks_blind_forecasts_before_accepting_later_outcomes(self):
        from tests.test_evaluation import frozen, release
        from tests.test_forecast import sample

        prior = sample() + [release(f"C{i}", 1, 2) for i in range(50)]
        orders = [release("first", 2, 3), release("second", 2, 2)]
        hidden = [{k: v for k, v in r.items() if k not in ("arrival", "usable")} for r in orders]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source, out = root / "cases.json", root / "view.json"
            page = root / "comparison.html"
            common = [
                "--archive",
                str(root / "review.db"),
                "--evidence",
                str(out),
                "--report",
                str(page),
            ]

            def run(packet, *flags, reject=None):
                source.write_text(json.dumps(packet), encoding="utf-8")
                stdout, stderr = io.StringIO(), io.StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = main(["--evaluate", str(source), *common, *flags])
                if reject:
                    self.assertEqual(code, 2)
                    self.assertIn(reject, stderr.getvalue())
                    self.assertEqual(stdout.getvalue(), "")
                    return
                self.assertEqual(code, 0, stderr.getvalue())
                return json.loads(out.read_bytes())

            blind = run(frozen(prior + hidden, through="2027-02-04"))
            self.assertEqual(blind["combined"]["matched"], 0)
            self.assertEqual(blind["unresolved"], 2)
            self.assertEqual(len(blind["records"][0]["control_dates"]), 11)
            self.assertEqual(blind["records"][0]["control_dates"]["latest"], "2027-02-11")
            flags = ["--compare", blind["snapshot"]]
            later = frozen(prior + [hidden[1], orders[0]])
            scored = run(later, *flags)
            check = scored["issue_check"]
            self.assertEqual(check["snapshot"], blind["snapshot"])
            self.assertEqual((check["decisions"], check["forecasts"], check["resolved"]), (2, 2, 1))
            self.assertEqual(scored["combined"]["matched"], 1)
            saved = out.read_bytes(), page.read_bytes()
            run(frozen(prior + orders[:1]), *flags, reject="release set")
            run(
                frozen(prior + [orders[0], dict(orders[1], latest_due="2027-02-10")]),
                *flags,
                reject="decision facts",
            )
            run(frozen(prior + orders, false_alarm_cents=5), *flags, reject="settings")
            run(frozen(prior + orders), "--compare", scored["snapshot"], reject="outcome")
            self.assertEqual((out.read_bytes(), page.read_bytes()), saved)
            out.write_bytes(b"")
            page.write_bytes(b"")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--replay", scored["snapshot"], *common, *flags]), 0)
            self.assertEqual((out.read_bytes(), page.read_bytes()), saved)

    def test_frozen_split_replays_with_separate_selection_and_final_evidence(self):
        from tests.test_evaluation import frozen, release
        from tests.test_forecast import sample

        cal = [release(f"C{i}", 1, 2 if i < 45 else 4) for i in range(50)]
        history = frozen(sample() + cal + [release("F", 2, 4)])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source, out, html = root / "H.json", root / "E.json", root / "R.html"
            source.write_text(json.dumps(history), encoding="utf-8")
            options = ["--archive", str(root / "R.db"), "--evidence", str(out), "--report", str(html)]
            stdout = io.StringIO()
            with redirect_stderr(io.StringIO()), redirect_stdout(stdout):
                self.assertEqual(main(["--evaluate", str(source), *options]), 0)
            brief = json.loads(stdout.getvalue())
            self.assertNotIn("records", brief)
            self.assertNotIn("calibration_records", brief)
            self.assertEqual(brief["holdout"], 1)
            full = json.loads(out.read_bytes())
            earlier = full["calibration_records"]
            self.assertEqual(len(earlier), 50)
            (final,) = full["records"]
            self.assertEqual(final["line"], "F")
            self.assertEqual({r["calibration_group"] for r in earlier}, {final["adjustment"]["group"]})
            self.assertEqual({r["line"] for r in earlier}, {r["line"] for r in cal})
            self.assertEqual(final["adjustment"]["p90"], "2027-02-15")
            self.assertEqual(brief["frozen"], full["frozen"])
            original = (out.read_bytes(), html.read_bytes())
            encoded = (
                html.read_text(encoding="utf-8")
                .split('id="payload" type="application/json">')[1]
                .split("</script>")[0]
            )
            self.assertEqual(json.loads(encoded), full)
            source.write_text("{}", encoding="utf-8")
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--replay", full["snapshot"], *options]), 0)
            self.assertEqual((out.read_bytes(), html.read_bytes()), original)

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
