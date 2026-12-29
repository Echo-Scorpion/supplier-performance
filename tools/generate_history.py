"""Create a frozen fictional supply process. Independent of the analyzer."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

DISPATCH = (-2, -1, -1, 0, 0, 0, 0, 1, 1, 2)
INSPECTION = (0, 0, 0, 1)


def generate(seed=4317, *, shifted=False):
    random = Random(seed)
    start = date(2022, 1, 1)
    split = date(2026, 1, 1)
    rows = []
    # The same catalog item is received at two plants. Revision-prone loads
    # have different dispatch variation and one plant has a longer QA queue.
    for index in range(609):
        decision = start + timedelta(days=index * 3)
        for plant in ("East", "West"):
            moved = random.random() < 0.5
            original = decision + timedelta(days=8)
            latest = original + timedelta(days=3 * moved)
            season = (decision.month - 1) // 3
            supply = (0, 4, 0, 4)[season] + 4 * moved
            jitter = random.choice(DISPATCH)
            arrival = latest + timedelta(days=supply + jitter)
            hold = 1 if plant == "East" else 3
            if shifted and decision >= split and plant == "West":
                hold = 0
            ready = arrival + timedelta(days=hold + random.choice(INSPECTION))
            need = latest + timedelta(days=random.randint(2, 10))
            rows.append(
                {
                    "line": f"{plant[0]}-{index:04d}",
                    "plant": plant,
                    "part": "Clip",
                    "unit": "pc",
                    "supplier": "Blue Vale",
                    "qty": 12,
                    "required_qty": 12,
                    "ordered": str(decision - timedelta(days=3)),
                    "decision": str(decision),
                    "confirmed": str(decision if moved else decision - timedelta(days=2)),
                    "original_due": str(original),
                    "latest_due": str(latest),
                    "need_by": str(need),
                    "arrival": str(arrival),
                    "usable": str(ready),
                    "portions": [[str(arrival), 4], [str(ready), 8]],
                }
            )
    return {
        "schema": "history-v1",
        "source": "fictional",
        "seed": seed,
        "shifted": shifted,
        "holdout_start": str(split),
        "through": "2027-02-01",
        "false_ready_cents": 30000,
        "false_alarm_cents": 2000,
        "rows": rows,
    }


def threshold_history():
    """Independent partial-order example. The last 10 of the first 30 wait one to three days."""
    rows = []
    for i in range(24):
        start = date(2026, 1, 1) + timedelta(days=i * 3)

        def step(n):
            return (start + timedelta(days=n)).isoformat()

        ready = step(3 + (1, 2, 2, 1, 2, 3)[i % 6])
        rows.append(
            {
                "line": f"Lot-{i:02d}",
                "plant": "East",
                "supplier": "Bay",
                "part": "Pin",
                "unit": "pc",
                "inspection": "sample",
                "qty": 100,
                "required_qty": 30,
                "ordered": step(0),
                "confirmed": step(1),
                "decision": step(3),
                "original_due": step(3),
                "latest_due": step(3),
                "arrival": step(3),
                "need_by": step(5),
                "usable": ready,
                "portions": [[step(3), 20], [ready, 10]],
            }
        )
    return {"schema": "history-v1", "source": "fictional", "rows": rows, "through": "2027-01-01"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--seed", type=int, default=4317)
    parser.add_argument("--shifted", action="store_true")
    parser.add_argument(
        "--with-thresholds", action="store_true", help="Include 24 partial-quantity inspection histories"
    )
    args = parser.parse_args()
    data = generate(args.seed, shifted=args.shifted)
    if args.with_thresholds:
        data["rows"].extend(threshold_history()["rows"])
    args.file.parent.mkdir(parents=True, exist_ok=True)
    args.file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
