import itertools
import sys
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

from supplier_performance import (
    InvalidPacket,
    Line,
    Packet,
    Promise,
    Receipt,
    analyze,
    load_packet,
)
from supplier_performance.csvio import packet_from_bytes

ROOT = Path(__file__).resolve().parents[1]


def d(n):
    return date(2027, 1, n)


class DecisionTest(unittest.TestCase):
    def test_packet_and_receipt_do_not_retain_mutable_caller_lists(self):
        from supplier_performance import Clearance

        portions = [Clearance(1, d(4))]
        receipts = [Receipt("A", "L", 2, d(3), portions=portions)]
        packet = Packet([Line("L", d(1), 2)], [Promise("L", d(2), d(3))], receipts)
        portions.append(Clearance(1, d(5)))
        receipts.clear()
        result = analyze(packet).explain("L")
        self.assertEqual((result.received, result.cleared), (2, 1))
        self.assertIs(result.met_original, True)
        self.assertEqual(result.receipts[0].portions, (Clearance(1, d(4)),))
        self.assertIsNone(result.complete_usable)

    def setUp(self):
        self.packet = load_packet(ROOT / "examples/01-moved-promise")

    def test_receipt_partition_and_permutation(self):
        first, last = self.packet.receipts
        split = (replace(first, qty=3), replace(first, qty=3, receipt="extra"), last)
        expected = analyze(self.packet).as_dict()
        for rows in itertools.permutations(split):
            for promises in itertools.permutations(self.packet.promises):
                actual = analyze(replace(self.packet, receipts=rows, promises=promises))
                self.assertEqual(actual.as_dict(), expected)

    def test_same_day_is_zero_but_promise_cannot_freeze(self):
        line = Line("001", d(2), 3)
        packet = Packet((line,), (Promise("001", d(2), d(6)),), (Receipt("01", "001", 3, d(2), d(2)),))
        result = analyze(packet)
        detail = result.explain("001").as_dict()
        for name in ("first_usable_days", "complete_receipt_days", "complete_usable_days"):
            self.assertEqual(detail[name], 0)
        self.assertEqual(detail["excluded"], "no_promise")
        self.assertIsNone(detail["met_original"])
        self.assertEqual(result.counts(), {"met_original": 0, "met_frozen": 0, "scored_lines": 0})

    def test_freeze_at_first_arrival_and_hide_future_facts(self):
        earlier = analyze(self.packet, as_of=d(3)).explain("P1")
        self.assertEqual((earlier.received, earlier.frozen_due), (0, d(7)))
        partial = analyze(self.packet, as_of=d(8)).explain("P1")
        self.assertEqual((partial.excluded, partial.received, partial.cleared), ("open", 6, 6))
        held = analyze(self.packet, as_of=d(9)).explain("P1")
        self.assertEqual((held.waiting, held.frozen_due), (4, d(9)))
        self.assertIsNone(held.clearance_day(8))
        self.assertIs(held.met_frozen, True)
        self.assertIs(held.met_original, False)
        self.assertEqual(analyze(self.packet).explain("P1").clearance_day(8), d(11))

    def test_duplicate_before_overage(self):
        a, _ = self.packet.receipts
        with self.assertRaises(InvalidPacket) as ctx:
            analyze(replace(self.packet, receipts=(a, replace(a, source="other"))))
        self.assertEqual(ctx.exception.sources, ("receipts.csv:2", "other"))
        with self.assertRaisesRegex(ValueError, "Over-receipt"):
            analyze(replace(self.packet, receipts=(a, replace(a, receipt="extra"))))

    def test_duplicate_confirmation_keeps_provenance_but_tie_requires_review(self):
        a, b, c = self.packet.promises
        p = replace(self.packet, promises=(a, b, replace(b, source="duplicate"), c))
        result = analyze(p)
        self.assertEqual(result.as_dict(), analyze(self.packet).as_dict())
        self.assertEqual(len(result.explain("P1").promises), 4)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            analyze(replace(self.packet, promises=(a, replace(a, due=d(5)))))

    def test_never_infer_partial_score(self):
        for order in range(1, 9):
            for count in range(order + 1):
                p = Packet(
                    (Line("A", d(1), order),),
                    (Promise("A", d(1), d(6)),),
                    tuple(Receipt(str(i), "A", 1, d(i + 2), None) for i in range(count)),
                )
                a = analyze(p).explain("A")
                self.assertIs(a.met_original, (order <= 5) if count == order else None)
                self.assertEqual(a.outstanding, order - count)
                self.assertIsNone(a.complete_usable)
                self.assertEqual(a.cleared, 0)

    def test_strict_csv_and_mapping(self):
        files = {
            "lines.csv": b'\xef\xbb\xbfsource,ordered,qty,state\n"01\nX",2027-01-01,1,active\n',
            "receipts.csv": b"receipt,line,qty,arrived,usable\n",
            "promises.csv": b"line,confirmed,due\n",
        }
        with self.assertRaisesRegex(ValueError, "expected columns"):
            packet_from_bytes(files)
        p = packet_from_bytes(files, {"lines.csv": {"line": "source"}})
        self.assertEqual(p.lines[0].line, "01\nX")
        self.assertEqual(p.lines[0].source, "lines.csv:2-3")
        for row in [
            "A,20270101,1,active",
            "A,2027-01-01,-1,active",
            "A,2027-01-01,2",
            "A,2027-01-01,0,active",
            "A,2027-01-01,1,bad",
        ]:
            files["lines.csv"] = ("line,ordered,qty,state\n" + row).encode()
            with self.assertRaises(ValueError):
                analyze(packet_from_bytes(files))

    def test_strict_library_types_and_unknowns(self):
        for qty in (True, 0, 0.5):
            with self.assertRaises(ValueError):
                analyze(Packet((Line("a", d(1), qty),), (), ()))
        with self.assertRaisesRegex(ValueError, "Unknown line"):
            analyze(Packet((), (Promise("none", d(1), d(1)),), ()))
        with self.assertRaisesRegex(ValueError, "Unknown line"):
            analyze(Packet((), (), (Receipt("r", "none", 1, d(2)),)))

    def test_remapped_out_of_order_columns_preserve_exact_ids_and_ascii_quantities(self):
        files = {
            "lines.csv": b"qty,state,id,ordered\n0003,active,001,2027-01-01\n",
            "receipts.csv": b"line,receipt,usable,arrived,pieces\n001,007,,2027-01-03,03\n",
            "promises.csv": b"due,line,confirmed\n2027-01-03,001,2027-01-02\n",
        }
        mapping = {"lines.csv": {"line": "id"}, "receipts.csv": {"qty": "pieces"}}
        review = analyze(packet_from_bytes(files, mapping))
        line = review.explain("001")
        self.assertEqual((line.order.qty, line.waiting, line.receipts[0].receipt), (3, 3, "007"))
        self.assertEqual(review.counts(), {"met_original": 1, "met_frozen": 1, "scored_lines": 1})
        for invalid in ("", "00", " 3", "+3", "3.0", "3_0", "\uff13", "\u0663"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "lines.csv:2"):
                packet_from_bytes(
                    {**files, "lines.csv": files["lines.csv"].replace(b"0003", invalid.encode())},
                    mapping,
                )

    def test_unreadable_integer_includes_source_without_changing_interpreter_limits(self):
        limit = sys.get_int_max_str_digits()
        if not limit or limit >= 120000:
            self.skipTest("No decimal conversion limit within this CSV field")
        files = {
            "lines.csv": b"line,ordered,qty,state\nA,2027-01-01,1,active\n",
            "receipts.csv": b"receipt,line,qty,arrived,usable\nr,A,"
            + b"9" * (limit + 1)
            + b",2027-01-01,\n",
            "promises.csv": b"line,confirmed,due\n",
        }
        with self.assertRaisesRegex(ValueError, r"receipts.csv:2.*quantity"):
            packet_from_bytes(files)

    def test_partial_clearance_order_is_independent_of_arrival_and_input_order(self):
        from supplier_performance import Clearance

        packet = Packet(
            (Line("L", d(1), 5),),
            (Promise("L", d(1), d(4)),),
            (
                Receipt("b", "L", 2, d(4), d(4)),
                Receipt("a", "L", 3, d(2), portions=(Clearance(1, d(7)), Clearance(2, d(5)))),
            ),
        )
        partial = analyze(packet, as_of=d(5)).explain("L")
        self.assertEqual((partial.received, partial.cleared, partial.waiting), (5, 4, 1))
        self.assertEqual(
            (partial.first_usable, partial.complete_receipt, partial.complete_usable), (d(4), d(4), None)
        )
        self.assertIs(partial.met_original, True)
        self.assertEqual([partial.missing_on(d(i)) for i in range(1, 6)], [5, 2, 2, 0, 0])
        complete = analyze(packet).explain("L")
        self.assertEqual((complete.first_usable, complete.complete_usable), (d(4), d(7)))
        self.assertEqual(complete.clearance_day(3), d(5))
        self.assertEqual(complete.met_original, partial.met_original)
