# Supplier Performance & Lead Time Analyzer

[![Offline supplier checks](https://github.com/Echo-Scorpion/supplier-performance/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/Echo-Scorpion/supplier-performance/actions/workflows/check.yml)

**Ten pieces arrived. Six cleared inspection. Can the eight-piece job start?**

This offline Python CLI and library helps buyers check the supplier's original promise, receiving teams explain what arrived and planners see which pieces are still missing. Each purchase release counts once, even across several shipments. Inspection delays stay separate from the delivery score.

## Try a moved promise

Use Python **3.13 or 3.14** from the repository root. No installation, server, network access or third-party runtime packages are required. On Windows, `py -3.14` can replace `python`.

```sh
python app.py examples/01-moved-promise
```

Expected standard output for [this fictional order](examples/01-moved-promise/) is one JSON object.

```json
{"status": "ok", "met_original": 0, "met_frozen": 1, "scored_lines": 1, "lines": [{"line": "P1", "first_usable_days": 4, "complete_receipt_days": 8, "complete_usable_days": 10, "original_due": "2027-01-07", "frozen_due": "2027-01-09", "met_original": false, "met_frozen": true, "excluded": null}]}
```

**0 original met · 1 frozen met · 1 scored release.** P1 missed January 7 and met January 9. The last eligible revision was accepted before the first arrival. A January 6 update came after that arrival and cannot change the score.

| Date in 2027 | Evidence | What it means |
|---|---|---|
| January 1 | 10 ordered | Day zero |
| January 5 | 6 arrived and cleared | First usable pieces after 4 days. The promise history freezes here. |
| January 9 | 4 more arrived | Physical completion after 8 days. The job still lacks 2 cleared pieces. |
| January 11 | Final 4 cleared | Full clearance after 10 days. Free stock and station delivery remain unknown. |

To see what was known from the event dates on January 9, run the following command and open `work/buyer.html` locally. **Review availability** shows both the six-piece and eight-piece requirements.

```sh
python app.py examples/01-moved-promise --as-of 2027-01-09 --requests scenarios/moved-requests.json --report work/buyer.html --evidence work/buyer.json
```

## Who follows up?

In [the next case](examples/02-held-and-open/), P2 arrived on time with all three pieces awaiting clearance. Quality can check the hold. P3 has only two of eight pieces at the plant, so purchasing can follow up on the other six. The score is **1 original met, 1 frozen met, 1 scored release**. P3 remains open.

<details>
<summary>View the offline report for these two fictional releases</summary>

![P2 has three pieces delivered on time and no documented clearance. P3 remains open with six pieces outstanding.](docs/held.png)

Reproduce this view with `python app.py examples/02-held-and-open --as-of 2027-01-15 --report work/held.html`.

</details>

## Choose a starting point

| I want to… | Start here |
|---|---|
| Check three CSV files or handle invalid packets | [Input and output contract](SPEC.md) · [Six reference answers](expected/) |
| Use the library, install a wheel or resolve an error | [Usage and API](docs/usage.md) · [Troubleshooting](docs/usage.md#troubleshooting) |
| Explain holds, corrections, reservations and returns | [Decision rules](docs/policy.md) · [25-piece job](scenarios/pack-and-hold.expected.json) |
| Compare an expedite with an inspection slot | [Quantity example](scenarios/quantity-review.expected.json) · [Run the comparison](docs/usage.md#forecast-and-comparison) |
| Check whether a forecast held up | [Freeze history](docs/usage.md#freeze-history-before-testing-a-forecast) · [Check saved decisions](docs/usage.md#check-a-saved-forecast-batch) · [Results by plant](docs/checks.md#frozen-comparison) |
| Verify results or contribute a case | [Checks and limitations](docs/checks.md) · [Contributing](CONTRIBUTING.md) |

Run `python -m tools.demo` to generate nine fictional decisions, then open `work/demo/index.html`. The [source and provenance notes](THIRD_PARTY.md) cover the fixtures and screenshot. Keep reports private when working with your own data. HTML, JSON and archives include evidence.

## Maturity and limits

This is an **alpha** for local review. Adoption, operator time savings and operational forecast accuracy remain unverified. In a [synthetic comparison](docs/checks.md#forecast-evidence), the experimental model averaged 0.922 days of absolute error against 0.918 for the strongest simple controls. It missed the improvement and calibration targets.

CSV input cannot establish free stock, dated cancellations or station handoff. Timestamped planning uses whole pieces and explicit evidence. The application cannot book inventory, send supplier penalties, authorize production or write to an ERP. Scenario savings depend on supplied assumptions.

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE), [community expectations](CODE_OF_CONDUCT.md) and [private security reporting](SECURITY.md).
