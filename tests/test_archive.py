import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from supplier_performance.cli import main

ROOT = Path(__file__).resolve().parents[1]


class ArchiveTest(unittest.TestCase):
    def test_earlier_cutoff_cannot_hide_an_invalid_csv_or_replace_verified_outputs(self):
        self.packet = self.packet.parent / "moved"
        shutil.copytree(ROOT / "examples/01-moved-promise", self.packet)
        html = self.out.with_suffix(".html")
        opts = ("--as-of", "2027-01-09", "--archive", self.db, "--report", html, "--evidence", self.out)
        self.assertEqual(self.invoke(self.packet, *opts)["met_frozen"], 1)
        saved = self.out.read_bytes(), html.read_bytes()
        archive = self.invoke("--archive", self.db, "--list")
        for file, appended, error in (
            ("receipts.csv", "R3,P1,1,2027-01-12,", "Over-receipt"),
            ("promises.csv", "P1,2027-01-12,2027-01-13\nP1,2027-01-12,2027-01-14", "conflicting"),
        ):
            with self.subTest(file=file):
                path = self.packet / file
                original = path.read_bytes()
                changed = original.rstrip(b"\r\n") + b"\n" + appended.encode() + b"\n"
                path.write_bytes(changed)
                try:
                    message = self.invoke(self.packet, *opts, code=2)
                    self.assertIn(error, message)
                    self.assertIn(file, message)
                    self.assertEqual(changed, path.read_bytes())
                    self.assertEqual((self.out.read_bytes(), html.read_bytes()), saved)
                    self.assertEqual(self.invoke("--archive", self.db, "--list"), archive)
                finally:
                    path.write_bytes(original)

    def test_reject_non_json_numbers_and_diagnose_invalid_utf8_by_origin(self):
        mapping = self.out.with_name("headers.json")
        mapping.write_bytes(b'{"lines.csv":{},"lines.csv":{}}')
        self.assertIn("Duplicate JSON key", self.invoke(self.packet, "--mapping", mapping, code=2))
        mapping.write_bytes(b'{"lines.csv":1e999}')
        self.assertIn("Invalid JSON number", self.invoke(self.packet, "--mapping", mapping, code=2))
        path = self.packet / "promises.csv"
        path.write_bytes(path.read_bytes() + bytes([255]))
        self.assertIn("promises.csv", self.invoke(self.packet, code=2))

    def test_reject_existing_nonreview_sqlite_even_without_tables(self):
        conn = sqlite3.connect(self.db)
        conn.execute("PRAGMA application_id=123")
        conn.close()
        before = self.db.read_bytes()
        self.assertIn("dedicated", self.invoke(self.packet, "--archive", self.db, code=2))
        self.assertEqual(self.db.read_bytes(), before)

    def test_snapshot_encoding_remains_canonical(self):
        from supplier_performance.storage import encode, fingerprint, make_snapshot

        inputs = {"kind": "csv", "packet": {"a": "a,b\n"}}
        report = {"schema": "test", "lines": [{"line": "Δ"}]}
        key, bundle, body = make_snapshot(inputs, report)
        canonical = encode({"version": 1, "inputs": inputs, "review": report})
        self.assertEqual(canonical, bundle)
        self.assertEqual(key, fingerprint(canonical))
        self.assertEqual(body, encode(report))
        self.assertEqual(make_snapshot(inputs, report, keep_bundle=False), (key, None, body))

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="supplier review ")
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.packet = root / "held lines"
        shutil.copytree(ROOT / "examples/02-held-and-open", self.packet)
        self.db = root / "evidence.db"
        self.out = root / "review.json"

    def invoke(self, *args, code=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = main([str(x) for x in args])
        self.assertEqual(status, code, stderr.getvalue())
        if code:
            self.assertTrue(stderr.getvalue())
            self.assertFalse(stdout.getvalue())
            return stderr.getvalue()
        return json.loads(stdout.getvalue())

    def review(self, *args):
        return self.invoke(self.packet, "--archive", self.db, "--evidence", self.out, *args)

    def test_restore_and_review_changed_row(self):
        args = ("--as-of", "2027-01-15")
        verdict = self.review(*args)
        first = self.out.read_bytes()
        old = json.loads(first)
        self.assertEqual(old["lines"][0]["waiting"], 3)
        self.assertIsNone(old["lines"][0]["complete_usable"])
        self.assertEqual(old["due"]["frozen"]["still_outstanding"], 6)
        self.assertEqual(self.review(*args), verdict)
        self.assertEqual(self.out.read_bytes(), first)
        data = self.packet / "receipts.csv"
        data.write_text(data.read_text().replace("2027-01-04,", "2027-01-04,2027-01-10"))
        self.review(*args, "--compare", old["snapshot"])
        new = json.loads(self.out.read_bytes())
        self.assertNotEqual(new["snapshot"], old["snapshot"])
        self.assertEqual(new["lines"][0]["complete_usable"], "2027-01-10")
        self.assertEqual(new["changes"]["lines"][0]["line"], "P2")
        self.assertIn("receipts", new["changes"]["lines"][0]["fields"])
        data.unlink()
        self.assertEqual(
            self.invoke("--archive", self.db, "--replay", old["snapshot"], "--evidence", self.out),
            verdict,
        )
        self.assertEqual(self.out.read_bytes(), first)
        self.assertEqual(len(self.invoke("--archive", self.db, "--list")), 2)

    def test_duplicate_cannot_replace_a_valid_review(self):
        self.review()
        saved = self.out.read_bytes()
        data = self.packet / "receipts.csv"
        with data.open("a") as f:
            f.write("R2,P2,3,2027-01-04,\n")
        self.assertEqual(
            self.review(), {"status": "invalid", "receipt": "R2", "code": "duplicate_receipt"}
        )
        self.assertEqual(self.out.read_bytes(), saved)
        self.assertEqual(len(self.invoke("--archive", self.db, "--list")), 1)

    def test_interruption_and_recovery(self):
        self.review()
        saved = self.out.read_bytes()
        args = (self.packet, "--archive", self.db, "--evidence", self.out, "--as-of", "2027-01-08")
        with patch("supplier_performance.storage.os.replace", side_effect=OSError("interrupted")):
            self.assertIn("interrupted", self.invoke(*args, code=2))
        self.assertEqual(self.out.read_bytes(), saved)
        self.invoke(*args)
        self.assertNotEqual(self.out.read_bytes(), saved)
        self.assertEqual(len(self.invoke("--archive", self.db, "--list")), 2)

    def test_detect_modified_snapshot(self):
        self.review()
        key = json.loads(self.out.read_bytes())["snapshot"]
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE snapshots SET bundle = ?", (b"{}",))
        conn.close()
        self.assertIn("integrity", self.invoke("--archive", self.db, "--replay", key, code=2))

    def test_immutable_inputs_and_rejected_shapes(self):
        f = self.packet / "receipts.csv"
        before = f.read_bytes()
        self.invoke(self.packet, "--evidence", f, code=2)
        self.assertEqual(before, f.read_bytes())
        self.invoke(self.packet, "--evidence", self.packet / "new.json", code=2)
        self.invoke(self.packet, "--evidence", self.out, "--archive", self.out, code=2)
        self.assertFalse(self.out.exists())
        (self.packet / "junk.txt").write_text("invalid")
        self.assertIn("junk.txt", self.invoke(self.packet, code=2))

    def test_timestamped_cli(self):
        scenarios = ROOT / "scenarios"
        result = self.invoke(
            scenarios / "competing-jobs.json",
            "--options",
            scenarios / "compare-options.json",
            "--evidence",
            self.out,
        )
        report = json.loads(self.out.read_bytes())
        self.assertEqual(result["scored_lines"], 1)
        self.assertEqual(report["options"]["review_first"], "Advance both balances")
        self.assertEqual(report["jobs"][1]["short"], 2)

    def test_quantity_request_replays_after_removal(self):
        request = self.out.with_name("needs.json")
        request.write_text(
            json.dumps(
                {
                    "schema": "requests-v1",
                    "requests": [{"line": "P1", "required_qty": 8, "need_by": "2027-01-09"}],
                }
            )
        )
        self.invoke(
            ROOT / "examples/01-moved-promise",
            "--as-of",
            "2027-01-09",
            "--requests",
            request,
            "--evidence",
            self.out,
            "--archive",
            self.db,
        )
        saved = json.loads(self.out.read_bytes())
        self.assertEqual(saved["lines"][0]["forecasts"][0]["pending_clearance"], 2)
        request.unlink()
        self.invoke("--archive", self.db, "--replay", saved["snapshot"], "--evidence", self.out)
        self.assertEqual(json.loads(self.out.read_bytes()), saved)

    def test_rolling_validation_has_its_own_contract(self):
        from tests.test_forecast import request, sample

        history = self.out.with_name("history.json")
        history.write_text(
            json.dumps(
                {
                    "schema": "history-v1",
                    "holdout_start": "2027-01-01",
                    "through": "2027-02-01",
                    "rows": sample() + [request()],
                }
            )
        )
        data = self.invoke("--evaluate", history, "--evidence", self.out, "--archive", self.db)
        self.assertEqual(data["schema"], "evaluation-v1")
        self.assertEqual(data["unresolved"], 1)
        saved = self.out.read_bytes()
        self.invoke(
            "--archive", self.db, "--replay", json.loads(saved)["snapshot"], "--evidence", self.out
        )
        self.assertEqual(self.out.read_bytes(), saved)
        self.invoke(self.packet, "--evaluate", history, code=2)
        self.invoke("--evaluate", history, "--evidence", history, code=2)
