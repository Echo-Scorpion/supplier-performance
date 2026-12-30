import unittest
from datetime import date, timedelta

from tests.test_forecast import request, sample


def measure(rows):
    from supplier_performance.evaluation import evaluate

    return evaluate(
        {
            "schema": "history-v1",
            "source": "fictional",
            "holdout_start": "2027-01-01",
            "through": "2027-02-01",
            "rows": rows,
            "false_ready_cents": 1000,
            "false_alarm_cents": 200,
        }
    )


def release(name, month, delay, **overrides):
    """Issue on the fourth, revised promise on the eleventh, truck on the twelfth."""
    row = request()
    for field in ("ordered", "decision", "confirmed", "original_due", "latest_due", "need_by"):
        row[field] = date.fromisoformat(row[field]).replace(month=month).isoformat()
    row.update(line=name, arrival=str(date(2027, month, 12)), usable=str(date(2027, month, 11 + delay)))
    return {**row, **overrides}


def frozen(rows, **extra):
    return dict(
        schema="history-v1",
        source="fictional",
        calibration_start="2027-01-01",
        holdout_start="2027-02-01",
        through=extra.pop("through", "2027-05-01"),
        rows=rows,
        **extra,
    )


class FrozenEvaluationTest(unittest.TestCase):
    def test_issue_can_preserve_an_observed_arrival_and_an_abstention_with_no_scores(self):
        from supplier_performance.evaluation import check_issue, evaluate

        held = release("held", 2, 1, arrival="2027-02-04")
        new = release("new", 2, 4, plant="West")
        blind = frozen(
            sample() + [dict(held, usable=None), dict(new, arrival=None, usable=None)],
            through="2027-02-04",
        )
        final = frozen(sample() + [new, held])
        issued, scored = evaluate(blind), evaluate(final)
        self.assertEqual(issued["records"][0]["forecast"]["basis"], "inspection")
        self.assertEqual(issued["abstained"], 1)
        self.assertEqual(
            check_issue(blind, issued, final, scored),
            dict(issued_through="2027-02-04", decisions=2, forecasts=1, resolved=1),
        )
        self.assertNotIn("scores", scored["records"][1])
        corrected = frozen(sample() + [new, dict(held, arrival="2027-02-03")])
        with self.assertRaisesRegex(ValueError, "decision facts"):
            check_issue(blind, issued, corrected, evaluate(corrected))

    def test_issue_cannot_substitute_rolling_results_empty_batches_or_hidden_future_rows(self):
        from supplier_performance.evaluation import check_issue, evaluate

        base = frozen(sample() + [dict(request(), decision="2027-02-01", need_by="2027-02-11")])
        rolling = {k: v for k, v in base.items() if k != "calibration_start"}
        empty = frozen(sample())
        outside = frozen(sample() + [release("future", 2, 2)], through="2027-02-03")
        for doc, message in ((rolling, "frozen"), (empty, "nonempty"), (outside, "outside")):
            report = evaluate(doc)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                check_issue(doc, report, doc, report)

    def test_frozen_boundary_control_overflow_cannot_pass_an_issue_comparison(self):
        from supplier_performance import Policy
        from supplier_performance.evaluation import check_issue, evaluate

        row = dict(
            request(),
            ordered="9999-12-18",
            confirmed="9999-12-19",
            decision="9999-12-20",
            original_due="9999-12-23",
            latest_due="9999-12-24",
            need_by="9999-12-30",
        )
        data = frozen([sample()[-1], row], through="9999-12-30")
        report = evaluate(data, policy=Policy(minimum=1))
        self.assertEqual(report["records"][0]["control_dates"], {})
        self.assertIn("supported range", report["records"][0]["control_reason"])
        with self.assertRaisesRegex(ValueError, "control predictions"):
            check_issue(data, report, data, report)

    def test_issue_verification_detects_changed_predictions_even_with_the_same_inputs(self):
        from copy import deepcopy

        from supplier_performance.evaluation import check_issue, evaluate

        prior = sample()
        case = release("F", 2, 3)
        blind = frozen(prior + [dict(case, arrival=None, usable=None)], through="2027-02-04")
        final = frozen(prior + [case])
        issued = evaluate(blind)
        scored = evaluate(final)
        self.assertEqual(check_issue(blind, issued, final, scored)["resolved"], 1)
        for name in ("latest", "challenger"):
            altered = deepcopy(scored)
            altered["records"][0]["scores"][name]["prediction"] = "2027-02-19"
            with self.assertRaisesRegex(ValueError, "prediction"):
                check_issue(blind, issued, final, altered)
        altered = deepcopy(scored)
        altered["records"][0]["forecast"]["p90"] = "2027-02-19"
        with self.assertRaisesRegex(ValueError, "prediction"):
            check_issue(blind, issued, final, altered)

    def test_issue_verification_uses_only_facts_visible_when_issued(self):
        from supplier_performance.evaluation import check_issue, evaluate

        prior = sample()
        case = release("F", 2, 3, arrival="2027-02-03", arrival_recorded="2027-02-05")
        blind = frozen(
            prior + [dict(case, arrival=None, arrival_recorded=None, usable=None)], through="2027-02-04"
        )
        final = frozen(prior + [case])
        issued = evaluate(blind)
        self.assertEqual(check_issue(blind, issued, final, evaluate(final))["forecasts"], 1)
        backdated = frozen(prior + [dict(case, arrival_recorded="2027-02-04")])
        with self.assertRaisesRegex(ValueError, "decision facts"):
            check_issue(blind, issued, backdated, evaluate(backdated))
        leaked = frozen(prior + [dict(case, usable=None)], through="2027-02-04")
        with self.assertRaisesRegex(ValueError, "outcome"):
            check_issue(leaked, evaluate(leaked), final, evaluate(final))
        changed = frozen([dict(prior[0], latest_due="2026-01-09"), *prior[1:], case])
        with self.assertRaisesRegex(ValueError, "history"):
            check_issue(blind, issued, changed, evaluate(changed))

    def test_an_unresolved_plant_blocks_global_selection_but_not_an_independent_plant(self):
        from supplier_performance import evaluate

        prior = sample()
        west = [dict(r, plant="West", line="W" + r["line"]) for r in prior]
        east_cal = [release(f"E{i}", 1, 2) for i in range(50)]
        pending = release("W-open", 1, 4, plant="West", usable_recorded="2027-02-01")
        final = [release("east", 2, 2), release("west", 2, 4, plant="West")]
        result = evaluate(frozen(prior + west + east_cal + [pending] + final))
        study = result["frozen"]
        self.assertEqual(study["selection"]["matched"], 50)
        self.assertEqual(study["unresolved_issued"], 1)
        self.assertIsNone(study["locked_control"])
        self.assertIsNone(study["locked_result"])
        self.assertEqual(result["combined"]["matched"], 2)
        self.assertEqual(study["comparison"]["raw"]["matched"], 1)
        self.assertEqual(study["plants"]["East"]["adjusted"]["matched"], 1)
        self.assertEqual(study["plants"]["West"]["adjusted"]["matched"], 0)
        self.assertEqual(result["records"][1]["adjustment"]["unresolved"], 1)

    def test_correction_cannot_precede_expected_arrival_or_supply_an_absent_probability(self):
        from supplier_performance import evaluate

        # Even a strong pattern of earlier clearance cannot be projected
        # before the forecast truck on the twelfth.
        early = [release(f"E{i}", 1, -2, arrival="2027-01-09") for i in range(50)]
        result = evaluate(frozen(sample() + early + [release("late", 2, 2)]))
        record = result["records"][0]
        self.assertEqual(record["forecast"]["arrival_p50"], "2027-02-12")
        self.assertEqual(record["adjustment"]["offset_days"]["challenger"], -5)
        self.assertEqual(record["adjustment"]["p50"], "2027-02-12")
        self.assertEqual(record["adjustment"]["p90"], "2027-02-12")
        adjusted = result["frozen"]["comparison"]["adjusted"]
        self.assertEqual(adjusted["models"]["challenger"]["bias"], 1)
        self.assertIsNone(adjusted["brier"])
        self.assertIsNone(adjusted["models"]["challenger"]["cost_cents"])

    def test_every_decision_has_a_period_and_partial_calibration_is_separate(self):
        from supplier_performance import Policy, evaluate

        rows = [
            sample()[0],
            release("ok", 1, 2),
            release("part", 1, 2, required_qty=6),
            release("open", 1, 3, usable_recorded="2027-02-01"),
            release("final", 2, 2),
        ]
        report = evaluate(frozen(rows), policy=Policy(minimum=1))
        study = report["frozen"]
        self.assertEqual(
            study["training_rows"]
            + len(report["calibration_records"])
            + study["follow_up_rows"]
            + report["holdout"],
            5,
        )
        self.assertEqual(study["partial"]["holdout"], 1)
        self.assertEqual(study["selection"]["holdout"], 2)
        self.assertEqual(study["unresolved_issued"], 1)
        self.assertEqual(report["records"][0]["adjustment"]["matched"], 1)

    def test_public_predict_uses_document_cutoffs_and_raw_lists_use_visible_history(self):
        from supplier_performance import Policy, evaluate, predict

        test = release("final", 3, 2)
        data = frozen([sample()[0], release("first", 1, 2), release("peer", 2, 2), test])
        policy = Policy(minimum=1)
        direct = predict(test, data, policy=policy)
        self.assertEqual(direct, evaluate(data, policy=policy)["records"][-1]["forecast"])
        self.assertEqual(direct["completed"], 1)
        self.assertEqual(predict(test, data["rows"], policy=policy)["completed"], 3)
        with self.assertRaisesRegex(ValueError, "history-v1"):
            predict(test, {"rows": data["rows"]})

    def test_unresolved_rolling_release_does_not_score_an_out_of_range_control(self):
        from supplier_performance import Policy, evaluate

        last = dict(
            request(),
            ordered="9999-12-18",
            confirmed="9999-12-19",
            decision="9999-12-20",
            original_due="9999-12-23",
            latest_due="9999-12-24",
            need_by="9999-12-30",
        )
        doc = dict(
            schema="history-v1",
            holdout_start="9999-12-01",
            through="9999-12-30",
            rows=[sample()[-1], last],
        )
        report = evaluate(doc, policy=Policy(minimum=1))
        self.assertEqual(report["unresolved"], 1)
        self.assertEqual(report["records"][0]["forecast"]["p50"], "9999-12-29")
        self.assertNotIn("scores", report["records"][0])

    def test_paired_bias_correction_is_available_to_every_control_on_the_same_cases(self):
        from supplier_performance import evaluate

        # Training forecasts the 14th. The next 45 cases clear on the 13th
        # and five on the 15th. Error ranks 25 and 46 are -1 and +1.
        cal = [release(f"cal-{i}", 1, 2 if i < 45 else 4) for i in range(50)]
        final = [release(f"case-{i}", 2, delay) for i, delay in enumerate((2, 2, 4))]
        result = evaluate(frozen(sample() + cal + final))
        first = result["records"][0]
        self.assertEqual(
            (first["forecast"]["p50"], first["forecast"]["p90"]), ("2027-02-14", "2027-02-14")
        )
        extra = first["adjustment"]
        self.assertEqual(extra["offset_days"]["challenger"], -1)
        self.assertEqual(extra["offset_days"]["latest"], 2)
        self.assertEqual(extra["upper_offset_days"], 1)
        self.assertEqual((extra["p50"], extra["p90"]), ("2027-02-13", "2027-02-15"))
        comparison = result["frozen"]["comparison"]
        raw, adjusted = comparison["raw"], comparison["adjusted"]
        self.assertEqual((raw["matched"], adjusted["matched"]), (3, 3))
        self.assertEqual((raw["p90_covered"], adjusted["p90_covered"]), (2, 3))
        self.assertEqual(adjusted["covered_before_p90"], 2)
        self.assertEqual(adjusted["models"]["challenger"]["mae"], 2 / 3)
        self.assertEqual(raw["models"]["challenger"]["mae"], 1)
        self.assertEqual(adjusted["models"]["offset_latest"]["mae"], 2 / 3)
        self.assertEqual(len(adjusted["models"]), 23)
        self.assertEqual(adjusted["improvement"], 0)
        self.assertEqual(adjusted["probability_n"], 0)
        self.assertEqual(result["combined"]["p90_covered"], 2)
        self.assertEqual(result["frozen"]["plants"]["East"]["adjusted"]["matched"], 3)
        self.assertFalse(result["target_pass"])

    def test_calibration_abstains_on_sparse_or_unresolved_lanes(self):
        from supplier_performance import evaluate

        cal = [release(f"cal-{i}", 1, 3) for i in range(50)]
        west = [dict(r, plant="West", line="W" + r["line"]) for r in sample()]
        for last, pending in [([], 0), ([dict(cal[-1], usable_recorded="2027-02-01")], 1)]:
            data = frozen(
                sample()
                + west
                + cal[:-1]
                + last
                + [release("final", 2, 3), release("other", 2, 3, plant="West")]
            )
            report = evaluate(data)
            a, b = report["records"]
            self.assertEqual(a["adjustment"]["matched"], 49)
            self.assertEqual(a["adjustment"]["unresolved"], pending)
            self.assertEqual(b["adjustment"]["matched"], 0)
            self.assertIsNone(a["adjustment"]["p50"])
            self.assertIsNone(b["adjustment"]["p90"])
            self.assertEqual(report["combined"]["matched"], 2)
            self.assertEqual(report["frozen"]["comparison"]["adjusted"]["matched"], 0)

    def test_a_missing_upper_date_stays_unknown_and_unknown_outcomes_receive_forecasts_only(self):
        from supplier_performance import Projection, Strategy, evaluate

        rows = sample() + [release(f"cal-{i}", 1, 2) for i in range(50)]
        strategy = Strategy(
            "median-only", lambda query, _: Projection(query.latest_due + timedelta(days=3))
        )
        final = release("open", 2, 4, usable_recorded="2027-05-02")
        report = evaluate(frozen(rows + [final]), strategy=strategy)
        open_row = report["records"][0]
        self.assertEqual(open_row["adjustment"]["p50"], "2027-02-13")
        self.assertIsNone(open_row["adjustment"]["p90"])
        self.assertNotIn("scores", open_row)
        self.assertEqual(report["frozen"]["comparison"]["adjusted"]["matched"], 0)
        later = evaluate({**frozen(rows + [final]), "through": "2027-05-02"}, strategy=strategy)
        self.assertEqual(open_row["adjustment"], later["records"][0]["adjustment"])
        self.assertEqual(later["frozen"]["comparison"]["adjusted"]["matched"], 1)
        self.assertEqual(later["frozen"]["comparison"]["adjusted"]["p90_n"], 0)

    def test_follow_up_interval_does_not_train_or_import_late_labels(self):
        from supplier_performance import evaluate

        data = frozen(
            sample()
            + [
                release("earlier", 1, 3, usable_recorded="2027-01-30"),
                release("at-lock", 1, 3, usable_recorded="2027-02-01"),
                release("later", 1, 4, decision="2027-01-10"),
                release("final", 2, 3),
            ],
            calibration_issue_end="2027-01-04",
        )
        report = evaluate(data)
        study = report["frozen"]
        self.assertEqual(study["selection"]["holdout"], 2)
        self.assertEqual(study["selection"]["matched"], 1)
        self.assertEqual(study["unresolved_issued"], 1)
        self.assertEqual(study["follow_up_rows"], 1)
        self.assertEqual(study["calibration_through"], "2027-01-31")
        self.assertEqual(report["records"][0]["forecast"]["completed"], 30)
        self.assertEqual(report["holdout"], 1)
        for end in ("2026-12-31", "2027-02-01", None):
            with self.subTest(end=end), self.assertRaisesRegex(ValueError, "calibration_issue_end"):
                evaluate({**data, "calibration_issue_end": end})
        del data["calibration_start"]
        with self.assertRaisesRegex(ValueError, "calibration_start"):
            evaluate(data)

    def test_no_label_after_training_or_other_test_release_can_enter_a_forecast(self):
        from supplier_performance import Projection, Strategy, evaluate

        prior = sample()
        late = dict(prior[0], line="lag", usable_recorded="2027-01-02")
        cases = [release("cal", 1, 4), release("first", 2, 3), release("next", 3, 4)]
        seen = []

        def inspect(query, cohort):
            seen.append((query.line, query.history_through, len(cohort)))
            self.assertTrue(all(row.decision.year == 2026 for row in cohort))
            last = next(row for row in cohort if row.line == "lag")
            self.assertIsNone(last.usable_recorded)
            self.assertIsNone(last.usable)
            return Projection(query.latest_due + timedelta(days=3))

        report = evaluate(frozen(prior + [late, *cases]), strategy=Strategy("fixed", inspect))
        self.assertEqual(seen, [(k, date(2026, 12, 31), 31) for k in ("cal", "first", "next")])
        self.assertEqual(report["holdout"], 2)
        self.assertEqual(report["frozen"]["selection"]["matched"], 1)
        self.assertEqual(report["records"][1]["forecast"]["censored"], 1)
        self.assertIsNone(report["frozen"]["locked_control"])
        self.assertIs(report["frozen"]["advisory_only"], True)
        self.assertNotIn("frozen", measure(prior + cases))

    def test_invalid_or_overlapping_windows_fail_before_forecasting(self):
        from supplier_performance import evaluate

        for start in ("2027-02-01", "2027-03-01", "2027-01-32", None):
            with self.subTest(start=start), self.assertRaisesRegex(ValueError, "calibration_start"):
                evaluate({**frozen(sample()), "calibration_start": start})

    def test_control_locked_on_validation_is_reported_even_if_another_wins_later(self):
        from supplier_performance import evaluate

        # Fifty completions on the revised due date, then two three days late.
        cal = [release(f"cal-{i}", 1, 0, arrival="2027-01-11") for i in range(50)]
        rows = sample() + cal + [release("one", 2, 3), release("two", 3, 3)]
        result = evaluate(frozen(rows))
        self.assertEqual(result["frozen"]["locked_control"], "latest")
        self.assertEqual(result["frozen"]["locked_result"]["mae"], 3)
        self.assertEqual(result["combined"]["models"][result["combined"]["best_control"]]["mae"], 0)
        self.assertEqual(result["combined"]["matched"], 2)
        self.assertEqual(result, evaluate(frozen(list(reversed(rows)))))
        changed = evaluate(frozen([*rows[:-2], release("one", 2, 9), rows[-1]]))
        self.assertEqual(changed["frozen"]["selection"], result["frozen"]["selection"])
        self.assertEqual(changed["records"][1], result["records"][1])


class EvaluationTest(unittest.TestCase):
    def test_simple_median_gets_same_approved_supplier_history(self):
        # Neither plant has direct supplier history. The shared group reports
        # 27 delays of three days and three of five days at each plant.
        rows = []
        for plant in ("East", "West"):
            rows.extend(
                dict(
                    r,
                    line=plant + "prior" + r["line"],
                    supplier="Other",
                    supplier_group="G",
                    plant=plant,
                )
                for r in sample()
            )
            for i in range(100):
                rows.append(
                    dict(
                        request(),
                        line=plant + str(i),
                        supplier_group="G",
                        plant=plant,
                        arrival="2027-01-12",
                        usable="2027-01-14" if i < 90 else "2027-01-16",
                    )
                )
        report = measure(rows)
        result = report["combined"]
        self.assertEqual(result["matched"], 200)
        self.assertEqual(result["p90_covered"], 180)
        self.assertFalse(report["target_pass"])
        self.assertEqual(result["best_control"], "cohort")
        self.assertEqual(result["models"]["cohort"]["mae"], 0.2)
        self.assertEqual(result["improvement"], 0)

    def test_twenty_percent_error_reduction_meets_the_inclusive_boundary(self):
        from supplier_performance import Projection, Strategy, evaluate

        rows = sample() + [dict(request(), arrival="2027-01-12", usable="2027-01-19")]
        report = evaluate(
            dict(schema="history-v1", holdout_start="2027-01-01", through="2027-01-20", rows=rows),
            strategy=Strategy("plus-four-v1", lambda *_: Projection(date(2027, 1, 15))),
        )
        score = report["combined"]
        self.assertEqual(score["models"][score["best_control"]]["mae"], 5)
        self.assertEqual(score["models"]["challenger"]["mae"], 4)
        self.assertEqual(score["improvement"], 0.2)
        self.assertTrue(report["full_line_checks"]["mae"])
        self.assertFalse(report["target_pass"])

    def test_ideal_signal_still_has_irreducible_discrete_error(self):
        from tools.sensitivity import noise_limits

        limits = noise_limits()
        self.assertEqual(limits["combinations"], 40)
        self.assertEqual(limits["minimum_expected_mae"], 36 / 40)
        self.assertEqual(limits["median_offset"], 0)
        self.assertEqual(limits["p90_offset"], 2)
        self.assertEqual(limits["p90_coverage"], 39 / 40)
        self.assertEqual(limits["previous_day_coverage"], 34 / 40)

    def test_decisions_after_need_date_never_join_prospective_metrics(self):
        result = measure(
            sample()
            + [
                {
                    **request(),
                    "decision": "2027-01-04",
                    "need_by": "2027-01-03",
                    "arrival": "2027-01-12",
                    "usable": "2027-01-14",
                }
            ]
        )
        self.assertEqual(result["combined"]["matched"], 0)
        self.assertEqual(result["abstained"], 1)
        self.assertIn("Need date", result["records"][0]["forecast"]["reason"])

    def test_independent_one_line_arithmetic(self):
        rows = sample() + [
            {
                **request(),
                "arrival": "2027-01-12",
                "usable": "2027-01-15",
                "portions": [["2027-01-12", 5], ["2027-01-15", 7]],
            }
        ]
        result = measure(rows)
        self.assertEqual(result["holdout"], 1)
        latest = result["combined"]["models"]["latest"]
        self.assertEqual((latest["bias"], latest["mae"], latest["late_pieces"]), (4, 4, 12))
        candidate = result["combined"]["models"]["challenger"]
        self.assertEqual(candidate["mae"], 1)
        self.assertEqual(candidate["late_pieces"], 7)
        self.assertEqual(candidate["false_ready"], 1)
        self.assertEqual(candidate["cost_cents"], 1000)
        self.assertEqual(result["combined"]["models"]["season_revision"]["mae"], 1)
        self.assertEqual(result["combined"]["actual_short_by_need"], 7)
        self.assertEqual(result["combined"]["known_shortage_n"], 1)
        self.assertEqual(result["combined"]["p90_covered"], 0)
        self.assertEqual(result["combined"]["probability_n"], 1)
        self.assertAlmostEqual(result["combined"]["brier"], 0.81)
        self.assertEqual(result["combined"]["arrival_mae"], 0)
        self.assertEqual(result["depth"]["20–49"]["matched"], 1)
        self.assertEqual(result["expedite"]["ordinary"]["matched"], 1)
        self.assertEqual(result["combined"]["probability_bands"][-1]["on_time"], 0)
        self.assertFalse(result["target_pass"])
        self.assertEqual(measure(list(reversed(rows))), result)

    def test_missing_labels_and_sparse_lanes_are_not_silent_wins(self):
        rows = sample() + [
            request(),
            {
                **request(),
                "line": "N2",
                "plant": "West",
                "arrival": "2027-01-10",
                "usable": "2027-01-10",
            },
        ]
        result = measure(rows)
        self.assertEqual(result["holdout"], 2)
        self.assertEqual(result["unresolved"], 1)
        self.assertEqual(result["abstained"], 1)
        self.assertEqual(result["combined"]["matched"], 0)
        self.assertFalse(result["full_line_checks"]["plant_p90"])
        self.assertFalse(result["target_pass"])

    def test_named_strategy_receives_only_visible_cohort_and_faces_unchanged_controls(self):
        from supplier_performance import Projection, Strategy, evaluate

        calls = []

        def allowance(query, cohort):
            self.assertIsNone(query.arrival)
            self.assertIsNone(query.usable)
            self.assertEqual(query.portions, ())
            self.assertIsInstance(cohort, tuple)
            self.assertTrue(all(r.plant == query.plant and r.decision < query.decision for r in cohort))
            self.assertEqual(len(cohort), 31)
            held = next(r for r in cohort if r.line == "lag")
            self.assertIsNone(held.usable)
            self.assertIsNone(held.usable_recorded)
            self.assertEqual(held.portions, ())
            calls.append(query.line)
            # Independently specified allowance, four days after the revised commitment.
            return Projection(query.latest_due + timedelta(days=4))

        prior = sample()[0]
        rows = sample() + [
            dict(prior, line="lag", usable_recorded="2027-01-07", portions=[[prior["usable"], 12]]),
            dict(prior, line="elsewhere", plant="West"),
            dict(request(), line="peer", plant="North"),
            dict(
                request(),
                arrival="2027-01-12",
                usable="2027-01-15",
                portions=[["2027-01-12", 5], ["2027-01-15", 7]],
            ),
        ]
        document = dict(schema="history-v1", holdout_start="2027-01-01", through="2027-02-01", rows=rows)
        baseline = evaluate(document)
        result = evaluate(document, strategy=Strategy("plus-four-v1", allowance))
        self.assertEqual(calls, ["new"])
        self.assertEqual(result["strategy"], "plus-four-v1")
        a, b = baseline["combined"], result["combined"]
        self.assertEqual(b["matched"], 1)
        self.assertEqual(b["models"]["challenger"]["mae"], 0)
        self.assertEqual(b["models"]["challenger"]["late_pieces"], 0)
        self.assertEqual(b["models"]["challenger"]["false_ready"], 0)
        self.assertEqual(b["p90_n"], 0)
        self.assertIsNone(b["planning_coverage"])
        self.assertEqual(b["probability_n"], 0)
        for name, metrics in a["models"].items():
            if name != "challenger":
                self.assertEqual(metrics, b["models"][name])
        self.assertEqual(evaluate(document), baseline)

    def test_regime_change_suspends_automatic_date(self):
        from supplier_performance import predict

        rows = sample()
        rows.extend({**r, "line": "r" + r["line"], "usable": "2026-03-31"} for r in rows[-12:])
        result = predict(request(), rows)
        self.assertEqual(result["status"], "changed")
        self.assertIsNone(result["p50"])

    def test_unreported_clearance_cannot_be_matched(self):
        row = {
            **request(),
            "arrival": "2027-01-11",
            "usable": "2027-01-12",
            "usable_recorded": "2027-02-02",
        }
        r = measure(sample() + [row])
        self.assertEqual(r["unresolved"], 1)
        self.assertEqual(r["combined"]["probability_n"], 0)
        self.assertIsNone(r["combined"]["arrival_mae"])
