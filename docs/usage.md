# Using the offline analyzer

## Start with the buyer's review

At the source root, use Python 3.13 or 3.14. All examples below use relative paths. On Windows a versioned launcher such as `py -3.13` can replace `python`.

```powershell
python app.py examples/01-moved-promise --as-of 2027-01-09 --requests scenarios/moved-requests.json --report work/buyer.html --evidence work/buyer.json --table work/buyer.csv
```

Open `work/buyer.html` in a local browser with JavaScript enabled. P1 has **0 original met, 1 frozen met, 1 scored**. Select **View evidence** to locate the third confirmation and both receipts. Select **Review availability** to see why eight pieces cannot yet be documented as cleared. The same case through January 11 has all ten cleared. The [policy guide](policy.md) shows the arithmetic.

- Find a release, receipt, supplier, part or plant in the release list. Filter by follow-up, a moved commitment, outstanding pieces, hold, exclusion or change. Up and down arrows move the selected release. Enter opens the detail. On small screens **Releases** or Escape returns to the filtered selection.
- **Review dispute** opens a local draft. Check the source, choose a category, explain the evidence and confirm the separation of delivery and inspection. **Save dispute** downloads `dispute-v1` JSON with the policy, snapshot, counts, line evidence and any comparison. Cancel discards the draft. Resolve corrections in the source process and import a new version. No message is sent.
- **Save JSON** downloads evidence for the entire review. **Print** uses the selected detail. Expand relevant evidence before printing. Source data is embedded in the HTML. Keep it local and protect it like the exports.
- `--table` creates a UTF-8 CSV with a BOM, quoted values and protective apostrophes on spreadsheet formula prefixes. In Excel or Power Query set identifiers to Text before import. The three counts at the start of each row are **review totals**. Never sum them across rows. Blank dates and missing stock evidence remain empty. JSON retains exact IDs.
- The final `known_at` column gives the knowledge cutoff for a timestamped review. It stays empty for date-only CSV input. Compare it alongside `as_of` and `snapshot`. In the pack example a 09:00 review with information through 08:35 shows 36 free, while knowledge through 09:00 includes the 08:40 reservation and leaves 24 free.

A successful CLI call prints one JSON object. Only `before_arrival` and `duplicate_receipt` are documented invalid business answers with exit code 0. Inspect `status` before accepting the file. Other input and I/O problems produce an error on stderr and exit code 2. An invalid review never replaces previously verified output. Keep inputs and outputs in separate directories.

## Python API

From the source root or an installed environment, pass the path to the directory containing the three CSVs.

```python
from supplier_performance import analyze, capture, forecast, load_packet, snapshot_report

packet = "examples/01-moved-promise"
review = analyze(load_packet(packet), policy="promise-v1")
assert review.counts() == {"met_original": 0, "met_frozen": 1, "scored_lines": 1}
assert review.explain("P1").clearance_day(8).isoformat() == "2027-01-11"

snapshot = snapshot_report(capture(packet, as_of="2027-01-09"))
need = forecast(snapshot, line="P1", required_qty=8, need_by="2027-01-09")
assert need["pending_clearance"] == 2 and need["free"] is None
```

`analyze` accepts an optional `datetime.date` cutoff and returns an immutable review.
`review.as_dict()` returns the CLI result. `capture` takes text cutoffs and copies the inputs for a detailed review.
Catch `InvalidPacket` for the two business findings and use `error.as_dict()` for their JSON structure.
Other validation errors raise `ValueError`. A missing file can raise `OSError`.

## Installation

Running from source needs only the standard library. To install a wheel, start with a clean checkout and a development environment prepared as in [build checks](checks.md#build-and-test). The build script uses the pinned local backend and checks both archives. It does not download dependencies or publish anything.

```powershell
python tools/release.py
python -m venv work/env
work/env/Scripts/python.exe -m pip install --no-index --no-deps dist/supplier_performance-0.1.0-py3-none-any.whl
work/env/Scripts/supplier-performance.exe work/env/share/supplier-performance/examples/01-moved-promise --report work/installed.html
```

On Unix use `work/env/bin/python` and `work/env/bin/supplier-performance`. Run `python -m supplier_performance` or the `supplier-performance` entry point in an installed environment. The wheel includes the first CSV packet, its expected answer, the pack-and-hold ledger, a threshold request and the contract under `share/supplier-performance` within the environment. The source distribution includes the full examples, tests and local tools. Extract it to a new directory to run the source commands.

## Troubleshooting

| Symptom | Next check |
| --- | --- |
| Expected only three files | Use a dedicated directory with exactly `lines.csv`, `promises.csv` and `receipts.csv`. Move exports and hidden files elsewhere. Check the [headers](../SPEC.md#input-files). |
| Exit 0 but `status` is `invalid` | Inspect the receipt named in the JSON and the row locations on stderr. Reconcile duplicate IDs or a clearance before arrival in the source. Rerun before relying on any previous output. |
| No score or a missing date | Inspect `excluded` and the first arrival. Check for a blank clearance, an open quantity or a promise confirmed too late. A null date stays unknown. |
| No forecast | Check the request's `reason`, the cutoff, eligible history and receiving windows. The three CSV files alone can establish observed thresholds. A historical estimate also needs compatible context and history. |
| HTML looks empty | Enable JavaScript for the trusted local report or read the JSON from `--evidence`. Use JSON for numbers beyond exact browser precision. |
| Unknown time zone | Check the spelling and the local IANA zone database. Use a fixed offset only where it describes the entire period correctly. |
| Archive replay differs | Check the snapshot ID, policy version, zone rules and report assets. Preserve the old export and replay into new paths. |

## Work with source revisions

```powershell
python app.py examples/02-held-and-open --as-of 2027-01-15 --archive work/reviews.db --report work/held.html --evidence work/held.json
python app.py --archive work/reviews.db --list
```

The first command prints a snapshot ID on stderr. Use the exact ID from `--list` or the JSON `snapshot` in place of `ID`.

```powershell
python app.py --archive work/reviews.db --replay ID --report work/recovered.html --evidence work/recovered.json
python app.py examples/02-held-and-open --as-of 2027-01-05 --archive work/reviews.db --compare ID --report work/changes.html
```

- An archive stores source contents, supplemental inputs, policy decisions and review data. A repeat with identical inputs is idempotent. SHA-256 covers the canonical envelope. SQLite transactions protect the archived row. The tool never overwrites an existing snapshot with a correction. A digest can detect changed bytes against a known ID. It cannot establish who supplied a record. Use a dedicated database and keep an independent backup.
- Replay checks stored integrity and recalculates the result with the installed engine. A calculation difference stops export. Preserve the original package version and original HTML for historical rendering. Byte-for-byte regeneration uses the same report assets and options. A comparison is a view over two snapshots. Supply `--compare ID` again when regenerating that view.
- Each file is staged beside its destination and replaced atomically. A filesystem interruption can leave a saved archive and a subset of the requested exports. Compare snapshot IDs and rerun `--replay` to recover all outputs. Never infer success from the presence of an old file.
- CSV `--as-of YYYY-MM-DD` includes that plant day. The whole packet must pass validation, including rows after the selected date. Later confirmations and receipts never enter the earlier calculation. CSV has no recording timestamps or dated cancellation history. The supplied cancellation state applies throughout. A historical reconstruction from a current CSV can differ from what the buyer knew then.
- For dated evidence use `--as-of` with an offset timestamp. `--known-at` defaults to that instant. A later knowledge cutoff explicitly restates the earlier effective view. To reproduce the correction example run `python -m tools.demo`, open `work/demo/correction.html` and expand **Compare revisions** and **Event history**. C01 replaces E06 and records why the arrival changes from Friday to Tuesday. The original result remains in `planner.html`.

## Timestamped supply

Use [pack-and-hold.json](../scenarios/pack-and-hold.json) as the minimal worked `supply-v1` layout. Calendar inputs and agreement revisions are supplied with the snapshot. Never replace an earlier revision in place.

| Record | Required meaning |
| --- | --- |
| Top level | `schema`, offset `as_of`, `plants`, `orders` and `events`. Optional `jobs`. |
| Plant | Named revision, `zone` and sorted, disjoint `windows` of [opening, exclusive cutoff] as HH:MM strings. ISO weekdays default to Monday through Friday. `closed` dates and `overrides` per date are mutually exclusive. |
| Order | Exact `line`, `at`, `plant`, `supplier`, `part`, `qty` and `unit` equal to `pc`. Optional `recorded_at`, `family`, `supplier_group`, `inspection` and `agreement` with revision, effective date, pack size, multiple in packs and demand. |
| Job | `job`, `recorded_at`, `plant`, `part`, `unit`, `qty` and offset `need_by`. If present, `at` sets a distinct effective time. |
| Event | Unique `id`, `line`, `kind` and offset `at`. `recorded_at` defaults to `at` and cannot precede it. Use the same chronology across lots and jobs. |
| Correction | A new event with `supersedes`, a later recording time and a nonblank `reason`. Keep kind, line, job and receipt identity for a replacement. A `void` withdraws a fact. Branches and orphaned dependent events require reconciliation. |

Event kinds are processed by time, then the following precedence and exact ID for ties.

| Kind | Meaning and fields |
| --- | --- |
| `promise` | Accepted commitment with plant-local `due` date |
| `arrive` | Unique physical `receipt` and ordered stock `qty` |
| `receive` | Book some or all arrived pieces in an eligible window |
| `clear` or `reject` | Move a held quantity from a specific receipt |
| `release` | Return a named job's reservation to free stock |
| `return` | Move a receipt quantity out of `from` equal to `held`, `free` or `rejected` |
| `reserve` | Deduct free quantity for a compatible `job` |
| `deliver` | Confirm station handoff against the named reservation |
| `expedite` | Record the decision instant and nonnegative integer `cost_cents` or explicit null if unpriced |
| `cancel` | Remove the release from scoring and planning after reconciling open reservations |
| `void` | Withdraw a prior event through the correction process |

Stock movements from arrival through delivery require `receipt` and positive integer `qty`. Never round a fraction into pieces. Do unit conversion upstream with the original agreement and retain the conversion evidence. Quantities and time cannot go backwards. For ambiguity at the same instant supply a finer timestamp. ISO timestamps must include `Z` or an explicit offset. Fixed offsets have no daylight-saving transitions. IANA names use the runtime's zone database. If absent, supply a locally approved zone database or a documented fixed offset appropriate for the period. No database is downloaded. The search for the next opening covers today and the following 366 days. Without a known opening the answer is unknown.

### A holiday announced after arrival

A single undated calendar applies to the entire supplied snapshot. For schedule
history, use a plant object with one `zone` and a `revisions` array. Each revision is a
complete schedule with a unique `version` or `revision`, an `effective_from` local day
and an offset `recorded_at` instant. For each date, take the latest effective start
known at the review cutoff and then the most recently recorded version for that
start. Missing coverage and ambiguous versions stop the review. A `weekly` map
can provide different opening pairs per ISO weekday. Optional `cutoff` clips the
windows at an exclusive time. `closed_dates` is another spelling for `closed`.

```json
{
  "zone": "-05:00",
  "revisions": [
    {"version":"week","effective_from":"2027-01-01","recorded_at":"2026-12-10T08:00Z",
     "windows":[["08:00","17:00"]],"cutoff":"15:00"},
    {"version":"holiday","effective_from":"2027-01-18","recorded_at":"2027-01-16T15:30Z",
     "windows":[["08:00","17:00"]],"cutoff":"15:00","closed_dates":["2027-01-18"]}
  ]
}
```

For this independent variant of the pack case, Friday's evidence points to
Monday 08:00. A restatement with Saturday's notice points to Tuesday 08:00.
Both retain the same physical score. Compare `eligible_revision` on the lot
and `calendar_signatures` in the review. Option comparisons require the same
visible schedule contents even if the name stays the same. Preserve the original
zone database with your environment for historical replay. Changed zone rules
that alter a decision will be caught by the replay comparison.

```powershell
python app.py scenarios/pack-and-hold.json --as-of 2027-01-15T16:00:00-05:00 --report work/friday.html
python app.py scenarios/pack-and-hold.json --requests scenarios/planning-requests.json --report work/planner.html --evidence work/planner.json --handoff work/handoff.json
python app.py scenarios/competing-jobs.json --options scenarios/compare-options.json --report work/actions.html
```

An earlier `--known-at` limits lateness and station deadline findings to what
could be observed by that earlier instant. It cannot establish a later miss.
When a restatement moves a receipt outside the effective period, use **Event
history** to see the reason without adding the corrected arrival to the earlier
quantity. Original and replacement IDs remain linked.

## Receive a planner handoff

`--handoff` produces a read-only `availability-v1` document from timestamped evidence.
It includes release and receipt IDs, plant, part, stock unit, calendar and agreement
references, balances, assignments and station evidence. Pricing, supplier performance,
disputes, forecasts and intervention assumptions stay in the review. The handoff describes
the current fixed snapshot. Do not add its free quantity to existing ERP balances.
Reconcile quantities by receipt ID and select one authoritative balance.

```python
import json
from pathlib import Path
from supplier_performance import validate_handoff

review = json.loads(Path("work/planner.json").read_bytes())
handoff = json.loads(Path("work/handoff.json").read_bytes())
validate_handoff(handoff, expected_snapshot=review["snapshot"],
                 expected_as_of="2027-01-19T09:00:00-05:00",
                 expected_known_at="2027-01-19T09:00:00-05:00")
press = next(job for job in handoff["jobs"] if job["job"] == "Press")
assert press["short"] == 1 and press["material_ready"] is False
```

When a receipt supplied a station, `station_events` identifies its delivery events,
jobs, quantities and occurrence and recording timestamps. A completed job uses the
last contributing delivery. The validator checks the delivery totals and chronology,
unique arrival origins and the allocation of free pieces to the earliest need.
Reassigning the last piece from an earlier job to a later job is rejected even if
the grand total still balances.

Validation returns normally on success and raises `ValueError` on a consistency error.
It cannot authenticate a source. Use a snapshot reference from an independently verified
review and compare cutoffs before using any observation. A stale read must be refreshed.
The receiving system owns its current reservations, bookings and production decisions.

## Forecast and comparison

```powershell
python tools/generate_history.py work/history.json
python app.py --evaluate work/history.json --report work/comparison.html --evidence work/comparison.json
python tools/generate_history.py work/thresholds.json --with-thresholds
python app.py scenarios/quantity-review.json --requests scenarios/quantity-requests.json --history work/thresholds.json --options scenarios/quality-options.json --report work/quantity.html
```

A [requests-v1](../scenarios/quantity-requests.json) object lists distinct `line`, `required_qty` and plant-local `need_by` triples. Date estimates apply through the end of that day. For a CSV add the plant, supplier, part and `unit` of `pc` to each forecast request. Optional family, supplier group, inspection category and Boolean expedited status must agree with any recorded values. The optional `policy` object sets positive integers `minimum`, `recent` and `drift_days`. Thresholds are cumulative within one purchase release. They do not reserve stock or pool orders.

A `history-v1` document supplies `rows` and optional `through`. For evaluation include `holdout_start`, `through`, a source label, and optionally `false_ready_cents` and `false_alarm_cents`. The [generator](../tools/generate_history.py) illustrates the full schema. Each line must be unique. Mandatory row fields are line, plant, supplier, part, unit, qty, ordered, decision, confirmed, original_due, latest_due and need_by. Add required_qty for partial thresholds. Optional `arrival` and `usable` dates are when the threshold was physically reached and cleared. Include `arrival_recorded` and `usable_recorded` whenever reporting was delayed. Otherwise occurrence is assumed to be recording. Optional `portions` pairs of [clearance day, pieces] must explain the usable threshold. A missing portions list disables late-quantity comparisons for that line. Forecast input is restricted to documented features and earlier compatible decisions. See [method and assumptions](policy.md).

Use `options-v1` independently from forecasting. [The cross-plant example](../scenarios/compare-options.json) models transfers, separate balances, alternate supply and changed jobs. [The inspection example](../scenarios/quality-options.json) ties each available time to a finite capacity slot. Supply `success_bp` in basis points and costs in integer cents. Each alternative consumes the baseline only once and has its own explanatory job assignments. Do not add a forecast to physical stock.

### Freeze history before testing a forecast

For a fixed time split, choose the three windows before examining any final
outcome. This example in the source checkout uses a fictional generator.
It allows one month for November decisions to resolve before the test begins.

```python
import json
from pathlib import Path
from tools.generate_history import generate

seed = 736121
history = generate(seed, shifted=False)
for row in history["rows"]:
    row["line"] = f"S{seed}-" + row["line"]
history.update(calibration_start="2025-01-01", calibration_issue_end="2025-11-30")
path = Path("work/frozen.json")
path.parent.mkdir(parents=True, exist_ok=True)
with path.open("x", encoding="utf-8") as target:
    json.dump(history, target)
```

```sh
python app.py --evaluate work/frozen.json --report work/frozen.html --evidence work/frozen-results.json
```

Open **Frozen history**. The control chosen before testing used 222 full
calibration outcomes. The comparison above it shows the strongest control
after scoring 244 later releases. Choose **Calibration decisions** in the
outcome filter and search for `Group 1` to trace earlier decisions for that
group. The JSON includes `frozen.selection`, `frozen.locked_control`,
`frozen.locked_result`, `frozen.comparison` and the individual
`calibration_records` and `records`. The console summary omits both record
arrays. See the [time rules](policy.md#rolling-and-frozen-evaluation) and
[results and limitations](checks.md#frozen-comparison).

Pass the **entire** `history-v1` document to `predict(request, history)`,
`forecast(..., history=history)` or `--history` to preserve the observation
cutoff and any training freeze. A bare list in Python carries no document
cutoffs and uses history visible at the decision. Neither path applies the
experimental corrections to a live request.

### Check a saved forecast batch

For a prospective comparison, keep each decision as originally issued.
Include all later releases in the selected batch, even if the model abstains.
Keep an arrival only when it was documented by the decision. Leave later
arrivals, clearance outcomes and clearance portions out of the first file.
Archive it before collecting outcomes. Keep its snapshot ID independently.

For a **fictional rehearsal**, the following code takes the first two test
orders from `work/frozen.json` above, withholds both outcomes and then
reveals just the first. Both outcomes already exist in the source example.
This demonstrates the comparison and supplies no prospective performance evidence.

```python
import json
from pathlib import Path

batch = json.loads(Path("work/frozen.json").read_bytes())
split = batch["holdout_start"]
earlier = [r for r in batch["rows"] if r["decision"] < split]
first, second = [r for r in batch["rows"] if r["decision"] >= split][:2]
hidden = [{k: v for k, v in row.items() if k not in ("arrival", "usable", "portions")}
          for row in (first, second)]
issued = dict(batch, rows=earlier + hidden, through=second["decision"])
followup = dict(batch, rows=earlier + [first, hidden[1]])
for name, doc in (("issued", issued), ("followup", followup)):
    with Path(f"work/{name}.json").open("x", encoding="utf-8") as target:
        json.dump(doc, target)
```

```powershell
python app.py --evaluate work/issued.json --archive work/forecasts.db --evidence work/issued-result.json
$issueId = (Get-Content -Raw work/issued-result.json | ConvertFrom-Json).snapshot
python app.py --evaluate work/followup.json --archive work/forecasts.db --compare $issueId --evidence work/checked.json --report work/checked.html
```

Expect `issue_check` to show two decisions, two forecasts and one resolved
forecast. Only the resolved forecast enters the error comparison. The
original record retains all eleven `control_dates`. The check requires
the same earlier history, settings, locked control, release IDs, decision
facts, predictions and adjustments. Only advance `through` and append outcome
evidence with its actual recording dates. A changed promise or corrected
history needs a separate, clearly identified analysis. A mismatch stops
the comparison before saving a new snapshot or replacing any export.

To reproduce the comparison, use `--replay` with the snapshot from
`work/checked.json` and `--compare` with the original issue ID in the same
archive. Replaying the later snapshot by itself gives its ordinary evaluation.
The comparison checks consistency. It cannot prove who supplied the evidence,
when it was collected or whether the outcomes were attributed correctly.

## Local customization and optional integrations

- CSV mappings are JSON objects keyed by filename, then canonical column name. For example `{"lines.csv":{"line":"release_id","ordered":"order_day"}}` with `--mapping mapping.json` renames just those columns. Supply exactly the expected columns after mapping.
- Use `analyze` and `review.explain(line)` for the immutable day-level library interface. `capture`, `snapshot_report`, `replay`, `forecast`, `predict`, `evaluate` and `compare_options` expose the extended views. All work locally.
- Build a separate template over `review-v1` or pass a trusted local stylesheet to `supplier_performance.reporting.render_report`. Keep display changes out of eligibility and calculation rules. Do not load scripts, mappings or styles from an untrusted export.
- An optional ERP adapter could retain purchase release ID, supplier acceptance source, arrival ID, calendar and packaging revisions, lot dispositions and named reservations. Join on stable identities. Compare the same snapshot against the ERP result using [independent expected values](../scenarios/pack-and-hold.expected.json). Preserve the ERP as owner of inventory and production decisions. No caller, shared library or ERP service is required.

### Try a local forecast strategy

Pass a named `Strategy` to `predict`, `forecast` or `evaluate` in trusted Python code.
This example uses the 24 inspection histories in `work/thresholds.json` generated above.
It abstains when the shipment has yet to arrive or a comparable clearance is unknown.

```python
import json
from datetime import timedelta
from pathlib import Path
from statistics import median_low
from supplier_performance import Projection, Strategy, capture, forecast, snapshot_report

def inspection_only(query, cohort):
    if query.arrival is None or any(row.usable is None for row in cohort):
        return None
    delay = median_low((row.usable - row.arrival).days for row in cohort)
    estimate = query.arrival + timedelta(days=delay)
    if estimate <= (query.closed_through or query.decision):
        return None
    return Projection(estimate)

strategy = Strategy("inspection-median-v1", inspection_only)
history = json.loads(Path("work/thresholds.json").read_bytes())
snapshot = snapshot_report(capture("scenarios/quantity-review.json"))
result = forecast(snapshot, line="Threshold", required_qty=30, need_by="2027-01-06",
                  history=history, strategy=strategy)
assert result["p50"] == "2027-01-06" and result["p90"] is None
assert result["short_free"] == 10
```

The callback sees the decision and an immutable tuple of earlier observations from
the selected cohort. Later outcomes, recording dates for those outcomes and detailed
clearance portions are withheld. The callback handles censoring and elapsed waits
within that cohort. The built-in support, process-change and calendar checks still
apply. Return `Projection(p50, p90, probability_by_need)` with calendar dates and an
optional probability between zero and one. Missing uncertainty stays unknown.
Return `None` to abstain. The separate arrival estimate stays with the built-in method.

Use `evaluate(history, strategy=strategy)` on a history with relevant decisions to
compare the named method with all eleven controls on the same matched releases. Inspect
abstentions and sample sizes as well as errors. The inspection example abstains on
all pre-arrival decisions. Keep a copy of the exact strategy code and version with
its results. External Python code runs in the caller's process. The CLI and archive
replay only run the built-in method and never load code from an input document.
