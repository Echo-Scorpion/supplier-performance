"""Repeat the same chronological evaluation across seeds and a plant process change."""

import argparse
import json
from pathlib import Path

from supplier_performance.evaluation import evaluate
from tools.generate_history import DISPATCH, INSPECTION, generate


def noise_limits():
    """Analytic check for this generator only, never available to an estimator."""
    offsets = sorted(a + b for a in DISPATCH for b in INSPECTION)
    n = len(offsets)
    median = offsets[(n - 1) // 2]
    quantile = offsets[(9 * n - 1) // 10]
    return {
        "combinations": n,
        "median_offset": median,
        "p90_offset": quantile,
        "minimum_expected_mae": sum(abs(x - median) for x in offsets) / n,
        "p90_coverage": sum(x <= quantile for x in offsets) / n,
        "previous_day_coverage": sum(x < quantile for x in offsets) / n,
    }


def _numbers(summary):
    challenger = summary["models"].get("challenger")
    control = summary["models"].get(summary["best_control"])
    return {
        "matched": summary["matched"],
        "control": summary["best_control"],
        "control_mae": control["mae"] if control else None,
        "mae": challenger["mae"] if challenger else None,
        "improvement": summary["improvement"],
        "p90_coverage": summary["coverage"],
        "nearest_day": summary["planning_coverage"],
        "false_ready": challenger["false_ready"] if challenger else None,
        "control_false_ready": control["false_ready"] if control else None,
        "false_alarms": challenger["false_alarm"] if challenger else None,
        "cost_cents": challenger["cost_cents"] if challenger else None,
        "control_cost_cents": control["cost_cents"] if control else None,
    }


def experiment(seeds):
    results = []
    for seed in seeds:
        for shifted in (False, True):
            report = evaluate(generate(seed, shifted=shifted))
            row = {
                "seed": seed,
                "shifted": shifted,
                "checks_pass": report["target_pass"],
                "abstained": report["abstained"],
                "holdout": report["holdout"],
                **_numbers(report["combined"]),
                "plants": {k: _numbers(v) for k, v in report["plants"].items()},
            }
            results.append(row)
            print(
                seed,
                "shift" if shifted else "stable",
                row["matched"],
                row["control"],
                "vs challenger",
                round(row["control_mae"], 3),
                round(row["mae"], 3),
                "change",
                round(row["improvement"] * 100, 1),
                "%",
                "P90",
                round(row["p90_coverage"] * 100, 1),
                "%",
                flush=True,
            )
    return {
        "schema": "sensitivity-v1",
        "source": "fictional",
        "noise_limits": noise_limits(),
        "results": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--seeds", type=int, nargs="+", default=[4317, 8035, 8036, 8037, 8038, 8039])
    args = parser.parse_args()
    result = experiment(args.seeds)
    args.path.parent.mkdir(parents=True, exist_ok=True)
    args.path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
