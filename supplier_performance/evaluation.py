"""Rolling-origin comparison. One prediction per release, with matched denominators."""

from collections import Counter
from dataclasses import asdict, replace
from datetime import timedelta
from statistics import median_low

from .csvio import day
from .estimation import Policy, Strategy, cohort_median, comparable, estimate, history_rows
from .model import iso

CONTROLS = (
    "original",
    "latest",
    "pooled",
    "plant",
    "recent",
    "quarter",
    "revision",
    "lead",
    "season_revision",
    "stage",
    "cohort",
)
MODELS = (*CONTROLS, "challenger")


def _calibration(matched):
    pairs = [
        (r["forecast"]["probability_by_need"], r["actual"] <= r["need_by"])
        for r in matched
        if r["forecast"]["probability_by_need"] is not None
    ]
    arrival_errors = [
        (day(r["arrival"]) - day(r["forecast"]["arrival_p50"])).days
        for r in matched
        if r["arrival"] and r["forecast"]["arrival_p50"] and r["forecast"]["basis"] != "inspection"
    ]
    buckets = []
    for k in range(5):
        rows = [(p, y) for p, y in pairs if min(4, int(5 * p)) == k]
        if rows:
            buckets.append(
                {
                    "from": k / 5,
                    "to": (k + 1) / 5,
                    "n": len(rows),
                    "on_time": sum(y for _, y in rows),
                    "mean_forecast": sum(p for p, _ in rows) / len(rows),
                }
            )
    return {
        "probability_n": len(pairs),
        "probability_bands": buckets,
        "brier": sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None,
        "arrival_n": len(arrival_errors),
        "arrival_mae": sum(map(abs, arrival_errors)) / len(arrival_errors) if arrival_errors else None,
        "arrival_bias": sum(arrival_errors) / len(arrival_errors) if arrival_errors else None,
    }


def _controls(query, candidates, cohort):
    done = [r for r in candidates if r.usable and r.part == query.part and r.supplier == query.supplier]
    local = [r for r in done if r.plant == query.plant] or done

    def shifted(rows):
        adjustments = [(r.usable - r.latest_due).days for r in (rows or local)]
        return (
            query.latest_due + timedelta(days=median_low(adjustments))
            if adjustments
            else query.latest_due
        )

    lead = [(r.usable - r.ordered).days for r in local]
    matched = [r for r in local if r.season == query.season and r.moved == query.moved]
    stage = shifted(local)
    if query.arrival and local:
        stage = query.arrival + timedelta(days=median_low((r.usable - r.arrival).days for r in local))
    stage = max(query.decision + timedelta(days=1), stage)
    return {
        "original": query.original_due,
        "latest": query.latest_due,
        "pooled": shifted(done),
        "plant": shifted(local),
        "recent": shifted(local[-20:]),
        "quarter": shifted([r for r in local if r.season == query.season]),
        "revision": shifted([r for r in local if r.moved == query.moved]),
        "season_revision": shifted(matched),
        "stage": stage,
        "cohort": cohort_median(query, candidates, cohort),
        "lead": query.ordered + timedelta(days=median_low(lead)) if lead else query.latest_due,
    }


def _metrics(row, prediction):
    error = (row.usable - prediction).days
    missing = None
    if row.portions:
        missing = max(0, row.required_qty - sum(q for d, q in row.portions if d <= prediction))
    return {
        "prediction": iso(prediction),
        "error": error,
        "late_pieces": missing,
        "false_ready": prediction <= row.need_by < row.usable,
        "false_alarm": row.usable <= row.need_by < prediction,
    }


def _summary(records, costs):
    matched = [r for r in records if r.get("scores")]
    n = len(matched)
    shortages = [r["short_by_need"] for r in matched if r["short_by_need"] is not None]
    results = {
        "matched": n,
        "holdout": len(records),
        "models": {},
        **_calibration(matched),
        "known_shortage_n": len(shortages),
        "actual_short_by_need": sum(shortages) if shortages else None,
        "p90_n": 0,
        "p90_covered": 0,
        "coverage": None,
        "planning_covered": 0,
        "planning_coverage": None,
        "best_control": None,
        "improvement": None,
        "no_extra_false_ready": None,
    }
    if not n:
        return results
    absolute = {}
    for model in MODELS:
        rows = [r["scores"][model] for r in matched]
        errors = [r["error"] for r in rows]
        absolute[model] = sum(map(abs, errors))
        ready = sum(r["false_ready"] for r in rows)
        alarms = sum(r["false_alarm"] for r in rows)
        priced = ready * costs[0] + alarms * costs[1] if None not in costs else None
        late = [r["late_pieces"] for r in rows if r["late_pieces"] is not None]
        results["models"][model] = {
            "mae": absolute[model] / n,
            "bias": sum(errors) / n,
            "late_pieces": sum(late) if late else None,
            "quantity_n": len(late),
            "false_ready": ready,
            "false_alarm": alarms,
            "cost_cents": priced,
        }
    bands = [r for r in matched if r["forecast"]["p90"]]
    hit = sum(r["actual"] <= r["forecast"]["p90"] for r in bands)
    service = [r for r in bands if r["forecast"]["planning_date"]]
    near = sum(r["actual"] <= r["forecast"]["planning_date"] for r in service)
    scores = results["models"]
    control = min(CONTROLS, key=lambda k: (scores[k]["mae"], scores[k]["false_ready"]))
    candidate, best = scores["challenger"], scores[control]
    results.update(
        {
            "p90_n": len(bands),
            "p90_covered": hit,
            "coverage": hit / len(bands) if bands else None,
            "planning_covered": near,
            "planning_coverage": near / len(service) if service else None,
            "best_control": control,
            "improvement": (absolute[control] - absolute["challenger"]) / absolute[control]
            if absolute[control]
            else None,
            "no_extra_false_ready": candidate["false_ready"] <= best["false_ready"],
        }
    )
    return results


def evaluate(document: dict, *, policy=Policy(), strategy: Strategy | None = None) -> dict:
    if document.get("schema") != "history-v1":
        raise ValueError("Expected history-v1")
    split = day(document["holdout_start"], "holdout_start")
    through = day(document["through"], "through")
    if through < split:
        raise ValueError("through must include holdout_start")
    costs = document.get("false_ready_cents"), document.get("false_alarm_cents")
    if any(v is not None and (type(v) is not int or v < 0) for v in costs):
        raise ValueError("Provide nonnegative integer costs in cents")
    rows = history_rows(document["rows"])
    previous = []
    records = []
    for row in rows:
        if row.decision > through:
            break
        if row.decision >= split:
            query = row.visible(row.decision)
            candidates = list(comparable(query, previous))
            forecast = estimate(query, candidates, policy=policy, strategy=strategy)
            outcome = row.visible(through)
            observed = outcome.usable
            record = {
                "line": row.line,
                "plant": row.plant,
                "need_by": iso(row.need_by),
                "quarter": row.season + 1,
                "expedited": row.expedited,
                "full_line": row.required_qty == row.qty,
                "actual": iso(observed),
                "arrival": iso(outcome.arrival),
                "required_qty": row.required_qty,
                "short_by_need": None,
                "forecast": forecast,
            }
            if forecast["status"] == "forecast" and observed:
                if row.portions:
                    record["short_by_need"] = max(
                        0, row.required_qty - sum(q for d, q in row.portions if d <= row.need_by)
                    )
                dates = _controls(query, candidates, forecast["cohort"])
                dates["challenger"] = day(forecast["p50"])
                record["scores"] = {name: _metrics(row, value) for name, value in dates.items()}
            records.append(record)
        previous.append(replace(row, portions=()))

    # Partial-quantity decisions are reported, but cannot satisfy the full-line target.
    full = [r for r in records if r["full_line"]]
    combined = _summary(full, costs)
    plants = {
        plant: _summary([r for r in full if r["plant"] == plant], costs)
        for plant in sorted({r["plant"] for r in full})
    }
    regimes = {
        str(k): _summary([r for r in full if r["quarter"] == k], costs)
        for k in sorted({r["quarter"] for r in full})
    }
    depth = {
        label: _summary([r for r in full if low <= r["forecast"]["completed"] < high], costs)
        for label, low, high in (
            ("0–19", 0, 20),
            ("20–49", 20, 50),
            ("50–99", 50, 100),
            ("100+", 100, float("inf")),
        )
    }
    expedited = {
        name: _summary([r for r in full if r["expedited"] == flag], costs)
        for name, flag in (("ordinary", False), ("expedited", True))
    }
    supported = [p for p in plants.values() if p["matched"] >= 50]
    controls = {
        "full_samples": combined["matched"] >= 200,
        "two_plants": len(supported) >= 2,
        "mae": combined["improvement"] is not None and combined["improvement"] >= 0.20,
        "false_ready": combined["no_extra_false_ready"] is True,
        "supported_p90": combined["p90_n"] >= 200 and 0.85 <= combined["coverage"] <= 0.95,
        "plant_p90": len(supported) >= 2
        and all(p["p90_n"] >= 50 and 0.85 <= p["coverage"] <= 0.95 for p in supported),
    }
    return {
        "schema": "evaluation-v1",
        **({"strategy": strategy.name} if strategy is not None else {}),
        "source": document.get("source", "unspecified"),
        "holdout_start": iso(split),
        "through": iso(through),
        "holdout": len(records),
        "unresolved": sum(not r["actual"] for r in records),
        "abstained": sum(r["forecast"]["status"] in {"changed", "insufficient"} for r in records),
        "statuses": dict(Counter(r["forecast"]["status"] for r in records)),
        "combined": combined,
        "plants": plants,
        "quarters": regimes,
        "depth": depth,
        "expedite": expedited,
        "policy": asdict(policy),
        "partial": _summary([r for r in records if not r["full_line"]], costs),
        "full_line_checks": controls,
        "target_pass": all(controls.values()),
        "false_ready_cents": costs[0],
        "false_alarm_cents": costs[1],
        "records": records,
    }
