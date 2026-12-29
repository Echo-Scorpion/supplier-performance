import json
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    return json.loads((ROOT / "scenarios/pack-and-hold.json").read_bytes())


def project(doc, **kwargs):
    from supplier_performance.ledger import replay

    return replay(doc, **kwargs)


class LedgerTest(unittest.TestCase):
    def test_late_reservation_release_cannot_repair_an_earlier_invalid_cancellation(self):
        doc = fixture()
        cancel = dict(id="C", kind="cancel", line="PO-10", at="2027-01-19T08:45-05:00")
        release = dict(doc["events"][-1], id="R", kind="release", at="2027-01-19T08:50-05:00")
        doc["events"].extend([cancel, release])
        for minute in ("08:46", "09:00"):
            with self.subTest(minute=minute), self.assertRaisesRegex(ValueError, "reservations"):
                project(doc, as_of=f"2027-01-19T{minute}-05:00")

        # Equal timestamps follow the documented movement order. A real
        # release at cancellation removes the reservation before the check.
        release["at"] = cancel["at"]
        final = project(doc)
        self.assertEqual(final["scored_lines"], 0)
        self.assertEqual(final["lines"][0]["excluded"], "cancelled")
        self.assertEqual(final["lines"][0]["stock"]["reserved"], 0)
        self.assertEqual(final["pools"], [])
        self.assertEqual([job["short"] for job in final["jobs"]], [12, 25])

    def test_earlier_knowledge_cannot_decide_unobserved_deadlines(self):
        from supplier_performance import planner_handoff

        doc = fixture()
        view = project(doc, as_of="2027-01-19T10:15-05:00", known_at="2027-01-14T12:00-05:00")
        self.assertEqual(view["lines"][0]["received"], 36)
        self.assertIsNone(view["lines"][0]["original_late_qty"])
        self.assertEqual(view["due"]["original"]["releases"], 0)
        self.assertEqual(view["due"]["frozen"]["releases"], 0)
        self.assertIsNone(view["jobs"][0]["station_by_need"])
        handoff = planner_handoff({**view, "snapshot": "e" * 64})
        self.assertIsNone(handoff["jobs"][1]["station_by_need"])

    def test_changing_nested_event_metadata_does_not_rewrite_a_review(self):
        doc = fixture()
        doc["events"][2]["origin"] = {"record": "log-6"}
        first = project(doc)
        doc["events"][2]["origin"]["record"] = "log-7"
        self.assertEqual(first["lines"][0]["events"][2]["origin"]["record"], "log-6")
        self.assertEqual(project(doc)["lines"][0]["events"][2]["origin"]["record"], "log-7")

    def test_restating_friday_preserves_the_reason_for_an_arrival_moved_to_tuesday(self):
        doc = fixture()
        friday = "2027-01-15T16:00:00-05:00"
        before = project(doc, as_of=friday)
        first_fix = dict(
            doc["events"][5],
            id="C1",
            supersedes="E06",
            at="2027-01-19T07:55:00-05:00",
            recorded_at="2027-01-20T10:00Z",
            reason="Friday was a dispatch notice",
        )
        second_fix = dict(
            first_fix,
            id="C2",
            supersedes="C1",
            at="2027-01-19T07:58:00-05:00",
            recorded_at="2027-01-21T10:00Z",
            reason="Corrected the carrier clock",
        )
        doc["events"].extend([second_fix, first_fix])
        self.assertEqual(project(doc, as_of=friday), before)
        one = project(doc, as_of=friday, known_at=first_fix["recorded_at"])
        line = one["lines"][0]
        self.assertEqual((line["received"], line["outstanding"], one["scored_lines"]), (36, 12, 0))
        self.assertEqual([lot["receipt"] for lot in line["lots"]], ["A"])
        events = {e["id"]: e for e in line["events"]}
        self.assertEqual(set(events), {"E01", "E02", "E03", "E04", "E05", "E06", "C1"})
        self.assertTrue(events["C1"]["outside_cutoff"])
        self.assertEqual(events["C1"]["reason"], "Friday was a dispatch notice")
        self.assertEqual(events["E06"]["replaced_by"], "C1")
        later = project(doc, as_of=friday, known_at=second_fix["recorded_at"])["lines"][0]
        self.assertEqual(later["received"], 36)
        self.assertEqual([e["id"] for e in later["events"] if e.get("outside_cutoff")], ["C1", "C2"])
        self.assertEqual(project(doc, known_at=second_fix["recorded_at"])["met_frozen"], 0)

    def test_overdue_unreceived_balance_is_still_a_buyer_exception_during_a_hold(self):
        doc = fixture()
        at = "2027-01-15T10:00:00-05:00"
        line = project(doc, as_of=at)["lines"][0]
        self.assertEqual((line["outstanding"], line["stock"]["held"]), (12, 12))
        self.assertEqual(line["original_late_qty"], 12)
        self.assertEqual(line["route"], "buyer")
        self.assertIn("inspection", line["reason"].lower())
        self.assertEqual(line["excluded"], "open")
        self.assertIsNone(line["met_original"])

    def test_calendar_correction_known_later_does_not_rewrite_friday(self):
        doc = fixture()
        weekly = {str(k): [["08:00", "17:00"]] for k in range(1, 6)}
        ordinary = {
            "version": "week",
            "weekly": weekly,
            "cutoff": "15:00",
            "effective_from": "2027-01-01",
            "recorded_at": "2026-12-10T08:00Z",
        }
        holiday = {
            **ordinary,
            "version": "holiday",
            "effective_from": "2027-01-18",
            "recorded_at": "2027-01-16T15:30Z",
            "closed_dates": ["2027-01-18"],
        }
        doc["plants"]["East"] = {"zone": "-05:00", "revisions": [ordinary, holiday]}
        friday = "2027-01-15T17:00-05:00"
        initial = project(doc, as_of=friday)
        later = project(doc, as_of=friday, known_at="2027-01-16T16:00Z")
        first = initial["lines"][0]["lots"][1]
        revised = later["lines"][0]["lots"][1]
        self.assertEqual(first["eligible_at"], "2027-01-18T08:00:00-05:00")
        self.assertEqual(first["eligible_revision"], "week")
        self.assertEqual(revised["eligible_at"], "2027-01-19T08:00:00-05:00")
        self.assertEqual(revised["eligible_revision"], "holiday")
        self.assertEqual(later["lines"][0]["cleared"], 24)
        self.assertEqual(initial["met_frozen"], later["met_frozen"])
        self.assertNotEqual(initial["calendar_signatures"], later["calendar_signatures"])
        doc["plants"]["East"]["revisions"] = [ordinary]
        self.assertEqual(initial, project(doc, as_of=friday))
        with self.assertRaisesRegex(ValueError, "calendar"):
            project(doc, as_of="2026-12-15T08:00Z")

    def test_dst_gap_and_reopened_interval_during_fall_back(self):
        from supplier_performance.calendar import ReceivingCalendar, instant, zone

        try:
            zone("America/New_York")
        except ValueError:
            self.skipTest("Optional IANA rules are absent on this interpreter")
        cfg = {"zone": "America/New_York", "weekdays": [7], "revision": "weekend"}
        spring = ReceivingCalendar({**cfg, "windows": [["02:05", "03:05"]]})
        self.assertEqual(
            spring.next_receiving(instant("2027-03-14T06:55Z")).isoformat(), "2027-03-14T03:00:00-04:00"
        )
        fall = ReceivingCalendar({**cfg, "windows": [["00:30", "01:15"]]})
        self.assertEqual(
            fall.next_receiving(instant("2027-11-07T05:20Z")).isoformat(), "2027-11-07T01:00:00-05:00"
        )

    def test_all_252_small_stock_states_no_false_station_or_inspection_penalty(self):
        from itertools import combinations_with_replacement

        from supplier_performance import planner_handoff, validate_handoff
        from supplier_performance.storage import make_snapshot

        outcomes = set()
        count = 0
        for delivery_day in ("2027-01-04", "2027-01-05"):
            for sent, reserved, cleared, booked, arrived in combinations_with_replacement(range(5), 5):
                doc = {
                    "schema": "supply-v1",
                    "as_of": delivery_day + "T13:00Z",
                    "plants": {"E": {"revision": "1", "zone": "UTC", "windows": [["08:00", "17:00"]]}},
                    "orders": [
                        {
                            "line": "R",
                            "qty": 4,
                            "part": "Clip",
                            "unit": "pc",
                            "supplier": "Bay",
                            "plant": "E",
                            "at": "2027-01-01T09:00Z",
                        }
                    ],
                    "jobs": [
                        {
                            "job": "Mill",
                            "qty": 4,
                            "part": "Clip",
                            "unit": "pc",
                            "plant": "E",
                            "recorded_at": "2027-01-01T08:00Z",
                            "need_by": delivery_day + "T16:00Z",
                        }
                    ],
                    "events": [
                        {
                            "id": "promise",
                            "line": "R",
                            "kind": "promise",
                            "at": "2027-01-01T10:00Z",
                            "due": "2027-01-04",
                        }
                    ],
                }
                for i, (kind, qty) in enumerate(
                    [
                        ("arrive", arrived),
                        ("receive", booked),
                        ("clear", cleared),
                        ("reserve", reserved),
                        ("deliver", sent),
                    ]
                ):
                    if qty:
                        event = {
                            "id": kind,
                            "kind": kind,
                            "qty": qty,
                            "line": "R",
                            "receipt": "Box",
                            "at": delivery_day + f"T10:0{i}Z",
                        }
                        if kind in {"reserve", "deliver"}:
                            event["job"] = "Mill"
                        doc["events"].append(event)
                result = project(doc)
                job, row = result["jobs"][0], result["lines"][0]
                self.assertEqual(job["short"], 4 - cleared)
                self.assertIs(job["material_ready"], sent == 4)
                self.assertEqual(job["reserved"], reserved - sent)
                self.assertEqual(row["stock"]["free"], cleared - reserved)
                self.assertEqual(row["stock"]["held"], booked - cleared)
                self.assertEqual(row["stock"]["at_gate"], arrived - booked)
                self.assertEqual(sum(row["stock"].values()), arrived)
                expected = None if arrived < 4 else delivery_day == "2027-01-04"
                self.assertIs(row["met_original"], expected)
                self.assertIs(row["met_frozen"], expected)
                self.assertEqual(result["scored_lines"], int(arrived == 4))
                key, _, _ = make_snapshot(doc, result, keep_bundle=False)
                exported = planner_handoff({**result, "snapshot": key})
                observed = json.loads(json.dumps(exported))
                validate_handoff(
                    observed,
                    expected_snapshot=key,
                    expected_as_of=doc["as_of"],
                    expected_known_at=doc["as_of"],
                )
                consumer = observed["jobs"][0]
                self.assertEqual(consumer["short"], 4 - cleared)
                self.assertEqual(sum(a["qty"] for a in consumer["assignments"]), cleared - reserved)
                self.assertEqual(consumer["delivered"], sent)
                self.assertIs(consumer["material_ready"], sent == 4)
                self.assertIs(consumer["station_by_need"], True if sent == 4 else None)
                outcomes.add((delivery_day, arrived, booked, cleared, reserved, sent))
                count += 1
        self.assertEqual(count, 252)
        self.assertEqual(len(outcomes), 252)

    def test_original_pack_and_receipt_linked_return(self):
        base = ROOT / "scenarios"
        doc = json.loads((base / "pack-and-return.json").read_bytes())
        expected = json.loads((base / "pack-and-return.expected.json").read_bytes())
        first = project(doc, as_of="2027-02-02T12:00Z")["lines"][0]
        mid = project(doc, as_of="2027-02-03T12:00Z")["lines"][0]
        final = project(doc)
        line = final["lines"][0]
        pack = line["agreement"]
        self.assertEqual(
            expected,
            {
                "agreement": pack["revision"],
                "whole_packs": pack["whole_packs"],
                "packs": pack["packs"],
                "whole_pack_excess": pack["whole_pack_excess"],
                "multiple_excess": pack["multiple_excess"],
                "first_free": first["stock"]["free"],
                "first_held": first["stock"]["held"],
                "second_free": line["lots"][1]["free"],
                "held_after_return": mid["stock"]["held"],
                "free_after_return": mid["stock"]["free"],
                "returned": line["stock"]["returned"],
                "net_free": line["stock"]["free"],
                "original": final["met_original"],
                "frozen": final["met_frozen"],
                "scored": final["scored_lines"],
            },
        )
        self.assertEqual(line["received"], 48)
        self.assertEqual(line["cleared"], 48)
        self.assertEqual(line["route"], "buyer")

    def test_group_summary_preserves_comparability_and_eligible_counts(self):
        doc = fixture()
        for name, process, qty in [("A", None, 48), ("B", "visual", 48), ("C", None, 24)]:
            row = {**doc["orders"][0], "line": name, "qty": qty}
            if process:
                row["inspection"] = process
            doc["orders"].append(row)
        report = project(doc)
        self.assertEqual(len(report["groups"]), 3)
        group = next(g for g in report["groups"] if g["scored_lines"])
        self.assertEqual(group["open"], 1)
        self.assertEqual(group["met_original"], 0)
        self.assertEqual(group["met_frozen"], 1)
        self.assertEqual(group["median_receipt_days"], 4)
        self.assertEqual(group["usable_n"], 0)
        self.assertIsNone(group["median_days"])

    def test_expedite_requires_a_cost_or_an_explicit_unknown(self):
        doc = fixture()
        event = {"kind": "expedite", "id": "rush", "line": "PO-10", "at": "2027-01-12T14:10Z"}
        doc["events"].append(event)
        with self.assertRaisesRegex(ValueError, "cost_cents"):
            project(doc)
        event["cost_cents"] = None
        self.assertIsNone(project(doc)["lines"][0]["expedite_cost_cents"])
        event["cost_cents"] = 1250
        self.assertEqual(project(doc)["lines"][0]["expedite_cost_cents"], 1250)

    def test_shared_checkpoints(self):
        expected = json.loads((ROOT / "scenarios/pack-and-hold.expected.json").read_bytes())
        doc = fixture()
        original = deepcopy(doc)
        fri = project(doc, as_of="2027-01-15T16:00:00-05:00")
        gate = fri["lines"][0]
        final = project(doc)
        line = final["lines"][0]
        job = next(job for job in final["jobs"] if job["job"] == "Press")
        self.assertEqual(
            expected,
            {
                "met_original": final["met_original"],
                "met_frozen": final["met_frozen"],
                "scored_lines": final["scored_lines"],
                "ordered": line["qty"],
                "demand": line["agreement"]["demand"],
                "packs": line["agreement"]["packs"],
                "excess": line["agreement"]["excess"],
                "friday_received": gate["received"],
                "friday_cleared": gate["cleared"],
                "friday_at_gate": gate["stock"]["at_gate"],
                "next_receiving": gate["lots"][1]["eligible_at"],
                "tuesday_cleared": line["cleared"],
                "tuesday_reserved": line["stock"]["reserved"],
                "tuesday_free": line["stock"]["free"],
                "press_short": job["short"],
                "delivered": job["delivered"],
                "press_material_ready": job["material_ready"],
            },
        )
        self.assertEqual(doc, original)
        self.assertEqual(gate["stock"]["held"], 12)
        self.assertEqual(gate["route"], "receiving")
        self.assertNotIn("E08", json.dumps(fri))
        self.assertEqual(project(doc, as_of="2027-01-19T08:00:00-05:00")["lines"][0]["cleared"], 24)
        doc["events"].reverse()
        self.assertEqual(project(doc), final)

    def test_restatement_keeps_the_original_snapshot(self):
        doc = fixture()
        before = project(doc)
        correction = {
            **doc["events"][4],
            "id": "E10",
            "qty": 20,
            "supersedes": "E05",
            "recorded_at": "2027-01-20T12:00:00-05:00",
            "reason": "Recount",
        }
        doc["events"].append(correction)
        self.assertEqual(project(doc), before)
        restated = project(doc, known_at=correction["recorded_at"])
        self.assertEqual(restated["lines"][0]["stock"]["free"], 20)
        self.assertEqual(restated["jobs"][1]["short"], 5)
        self.assertEqual(restated["met_frozen"], 1)
        self.assertEqual(restated["lines"][0]["events"][4]["replaced_by"], "E10")
        doc["events"].append({**correction, "id": "E11"})
        with self.assertRaisesRegex(ValueError, "branched"):
            project(doc, known_at=correction["recorded_at"])

    def test_return_rejection_and_real_handoff(self):
        doc = fixture()

        def event(kind, qty, **extra):
            doc["events"].append(
                {
                    "kind": kind,
                    "id": str(len(doc["events"])),
                    "qty": qty,
                    "receipt": "A",
                    "line": "PO-10",
                    "at": "2027-01-19T08:" + str(35 + len(doc["events"])) + ":00-05:00",
                    **extra,
                }
            )

        event("reject", 3)
        event("return", 2, **{"from": "rejected"})
        event("return", 1, **{"from": "free"})
        event("deliver", 12, job="Earlier")
        result = project(doc)
        self.assertEqual(
            result["lines"][0]["stock"],
            dict(free=23, reserved=0, held=9, at_gate=0, rejected=1, returned=3, delivered=12),
        )
        self.assertTrue(result["jobs"][0]["material_ready"])
        self.assertTrue(result["jobs"][0]["station_by_need"])
        self.assertEqual(result["jobs"][0]["station_completed_at"], "2027-01-19T13:47:00+00:00")
        self.assertIsNone(result["jobs"][1]["station_by_need"])
        self.assertEqual(result["jobs"][1]["short"], 2)
        self.assertEqual(result["met_frozen"], 1)
        event("deliver", 1, job="Earlier")
        with self.assertRaisesRegex(ValueError, "insufficient"):
            project(doc)

    def test_late_delivery_is_not_a_historical_on_time_handoff(self):
        doc = fixture()
        doc["events"].append(
            {
                "id": "D",
                "kind": "deliver",
                "line": "PO-10",
                "receipt": "A",
                "qty": 12,
                "at": "2027-01-19T09:20:00-05:00",
                "job": "Earlier",
            }
        )
        at_need = project(doc, as_of="2027-01-19T09:15:00-05:00")["jobs"][0]
        after = project(doc, as_of="2027-01-19T09:30:00-05:00")["jobs"][0]
        self.assertFalse(at_need["material_ready"])
        self.assertFalse(at_need["station_by_need"])
        self.assertTrue(after["material_ready"])
        self.assertFalse(after["station_by_need"])
        self.assertIsNone(at_need["station_completed_at"])
        self.assertEqual(after["station_completed_at"], "2027-01-19T14:20:00+00:00")

    def test_overclaims_duplicate_and_wrong_unit_fail_closed(self):
        for pos, change, error in [
            (8, {"qty": 13}, "excess reservations"),
            (5, {"receipt": "A"}, "duplicate_receipt"),
            (4, {"qty": 37}, "insufficient"),
            (6, {"at": "2027-01-15T15:30:00-05:00"}, "outside calendar"),
            (6, {"at": "2027-01-19T08:00:00"}, "UTC offset"),
            (8, {"job": "absent"}, "incompatible"),
            (1, {"id": "E01"}, "Duplicate event"),
        ]:
            with self.subTest(change=change):
                document = fixture()
                document["events"][pos].update(change)
                with self.assertRaisesRegex(ValueError, error):
                    project(document)
        doc = fixture()
        doc["orders"][0]["unit"] = "box"
        with self.assertRaisesRegex(ValueError, "stock pieces"):
            project(doc)

    def test_no_arrival_yet_and_no_invented_date(self):
        doc = fixture()
        result = project(doc, as_of="2027-01-13T15:00:00-05:00")
        self.assertEqual(result["lines"][0]["outstanding"], 48)
        self.assertIsNone(result["lines"][0]["first_usable"])
        self.assertEqual(result["lines"][0]["frozen_due"], "2027-01-15")
        self.assertEqual(result["jobs"][0]["short"], 12)
        self.assertEqual(result["jobs"][1]["short"], 25)

    def test_cutoff_scenarios(self):
        from supplier_performance.calendar import ReceivingCalendar, instant

        policy = fixture()["plants"]["East"]
        cal = ReceivingCalendar(policy)
        early = instant("2027-01-15T14:59:59-05:00")
        self.assertEqual(cal.next_receiving(early), early)
        at = instant("2027-01-15T15:00:00-05:00")
        self.assertEqual(cal.next_receiving(at), instant("2027-01-19T08:00:00-05:00"))
        shortened = ReceivingCalendar({**policy, "overrides": {"2027-01-16": [["09:00", "09:01"]]}})
        self.assertEqual(shortened.next_receiving(at), instant("2027-01-16T09:00:00-05:00"))
        self.assertIsNone(ReceivingCalendar({**policy, "windows": []}).next_receiving(at))
        self.assertEqual(project(fixture())["lines"][0]["calendar_revision"], "winter-1")
