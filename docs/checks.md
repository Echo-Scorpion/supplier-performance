# Verification and limits

## Six decisions you can check by hand

The repository includes six synthetic purchase packets and independent JSON answers. Each folder contains only the three input CSVs. Run `python app.py examples/01-moved-promise` and substitute the folder name for any other case.

| Input | Expected original met / frozen met / scored | Reason |
| --- | --- | --- |
| [01 · moved promise](../examples/01-moved-promise/) | [0 / 1 / 1](../expected/01-moved-promise.json) | Last four pieces arrive on the eligible revision and clear two days later. |
| [02 · held and open](../examples/02-held-and-open/) | [1 / 1 / 1](../expected/02-held-and-open.json) | P2 has arrived in full with no known clearance. P3 is still open. |
| [03 · no denominator](../examples/03-no-denominator/) | [0 / 0 / 0](../expected/03-no-denominator.json) | No score. One missing promise and one cancellation. |
| [04 · early clearance](../examples/04-clearance-too-early/) | [Invalid](../expected/04-clearance-too-early.json) | R1 has clearance before arrival. |
| [05 · two releases](../examples/05-two-releases/) | [1 / 2 / 2](../expected/05-two-releases.json) | Separate releases count once each. A same-day revision is ineligible. |
| [06 · duplicate](../examples/06-duplicate-receipt/) | [Invalid](../expected/06-duplicate-receipt.json) | R1 repeats. Stop before adding quantities. |

```sh
python verify.py
python verify.py --run python app.py
python -m unittest discover
```

The first command only reads the packets. The second runs the CLI against fresh copies, checks types, values and input preservation, and should end with `6/6 implementation cases matched.` Unit tests cover the README example, packet permutations, stock conservation, deadlines, replay, corrections, handoffs, forecasts and report rendering. The daylight-saving test skips if the local IANA database is unavailable.

## Build and test

In a fresh checkout with Python 3.13 or 3.14, run `python -m venv .venv`.
Activate with `. .venv/bin/activate` on Unix or `.\.venv\Scripts\Activate.ps1` in PowerShell.
The first install needs access to PyPI or a populated local wheel cache. The development lock includes x86-64 Windows, glibc Linux and Intel and Apple silicon macOS wheels. The analyzer itself has no third-party runtime requirements.

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-dev.txt
python -m ruff check supplier_performance tests tools setup.py app.py
python -m ruff format --check supplier_performance tests tools setup.py app.py
python tools/release.py
python tools/smoke.py --source-tests
```

The builder stages reviewed files, inspects the source archive, builds the wheel from that archive and checks its exact file list, license metadata and notices. Use a fresh output directory when previous distributions exist. For example, pass `--output work/packages` to the builder and `--dist work/packages` to the smoke test. The smoke test reruns tests from the extracted source, installs the wheel into a fresh environment without contacting a registry, runs the six packets, and checks library calls, replay, planner handoff and forecast results. Rebuild after editing any source.

## Browser checks

Only this check needs Node.js 24, npm, Playwright and Chromium. Use a fresh development environment. The setup commands download the locked packages and matching headless browser. Linux hosts missing browser libraries can use Playwright's `--with-deps` option on a disposable runner.

```sh
python -m tools.demo --zip work/walkthrough.zip
npm ci --ignore-scripts --no-fund --no-audit
npx --no-install playwright install --only-shell chromium
npm test
```

The optional ZIP contains the index, nine fictional reports, a planner handoff and the distribution notices. Extract it and open `index.html` locally. The browser test uses the original files in `work/demo/` in an offline browser context, exercises keyboard navigation, filters, dispute export, mobile layouts and scenario details, and checks for network requests. It writes screenshots to `work/browser/`. The [held order screenshot](held.png) corresponds to the generated `held.html`. This check covers Chromium only. Screen reader compatibility and operator effectiveness are unverified.

## Forecast evidence

The [history generator](../tools/generate_history.py) creates fictional East and West plants. Seed 4317 combines seasonal dispatch variation, promise revisions and inspection delays. The evaluation uses earlier available observations, withholds later outcomes and compares predictions on the same releases. See [forecast definitions](policy.md#forecast-definitions).

```sh
python tools/generate_history.py work/history.json
python app.py --evaluate work/history.json --evidence work/results.json --report work/comparison.html
```

The reference run matched 244 full releases in the 2026 holdout across two plants. It compared the experimental median against eleven simple controls. The quarter-plus-revision and same-cohort medians tied for the lowest mean absolute error. Choosing a winner on this holdout is descriptive. Selecting a model for operational use would require separate data.

| Method | Absolute error in days, total / releases | Mean error magnitude | False ready | False alarms |
| --- | --- | --- | --- | --- |
| Strongest simple medians | 224 / 244 | 0.918 days | 13 | 12 |
| Experimental median | 225 / 244 | 0.922 days | 13 | 12 |

The model missed the 20% improvement target. The raw 90th-percentile date covered 239 of 244 releases (98.0%), above the 85–95% target. The separate rounded planning date cannot replace it. Keep estimates advisory. The [installed smoke test](../tools/smoke.py) checks those error totals using the same full releases plus 24 separate partial-quantity cases. Open, abstained and unresolved observations matter when interpreting any comparison.

No operational improvement, adoption, human review speed or intervention savings have been established. The optional `python tools/benchmark.py --runs 3` measures a synthetic 10,000-release import, calculation and report write. It excludes browser rendering. A five-second median is a target, with no latency guarantee. A manual run of [Offline supplier checks](https://github.com/Echo-Scorpion/supplier-performance/actions/workflows/check.yml) includes this timing sample on public repositories. Pushes to main and pull requests run correctness checks without the benchmark.

### Frozen comparison

**Keep forecasts advisory.** In two additional fictional histories the
experimental median tied the strongest simple control. Changing one plant's
inspection wait exposed more false alarms without changing physical arrivals.

Repeat the [frozen example](usage.md#freeze-history-before-testing-a-forecast)
with seeds `736121` and `736122`. For each, use `shifted=False` and `shifted=True`.
Run each version with the November 30 calibration end and again without
`calibration_issue_end`. Choose fresh output paths. These are eight comparisons
of **two** histories. Changes to inspection and follow-up reuse the same orders.
Do not add their sample sizes.

Training stopped December 31, 2024. With decisions issued through December
2025, 10 of 242 and 11 of 242 calibration forecasts respectively were still
unresolved at year end. Both plants had pending forecasts. The analyzer
withheld the control choice and group adjustments. With December reserved for
follow-up, all 222 earlier forecasts resolved in each history. The quarter
and revision median won the tie with the same-cohort median in calibration
and again on the final orders. All 244 later decisions per history matched,
122 per plant, with outcomes observed through February 1, 2027.

| Seed and inspection | Control and shadow MAE (days) | Shadow bias (days) | Late pieces | False ready | False alarms | Assumed cost (cents) | Raw P90 hits | Adjusted P90 hits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 736121, stable | 218 / 244 = 0.893 | +0.230 | 792 | 11 | 13 | 356,000 | 238 / 244 | 238 / 244 |
| 736121, shorter wait | 456 / 244 = 1.869 | −1.270 | 424 | 5 | 41 | 232,000 | 240 / 244 | 240 / 244 |
| 736122, stable | 221 / 244 = 0.906 | +0.275 | 784 | 12 | 7 | 374,000 | 227 / 244 | 218 / 244 |
| 736122, shorter wait | 425 / 244 = 1.742 | −1.225 | 360 | 5 | 32 | 214,000 | 240 / 244 | 243 / 244 |

Late pieces count the quantity still uncleared on the predicted median day.
Positive bias means clearance came later. The assumed costs are 30,000 cents
per false ready and 2,000 per false alarm. They illustrate a tradeoff and
provide no evidence of actual savings. With the shorter wait, the fixed West
inspection component fell from three days to zero after the split. The truck
dates, issued forecasts and earlier calibration evidence were identical.

Neither the raw nor corrected median improved on the strongest control.
For the second stable history the adjusted P90 covered 218 of 244 overall,
yet covered 121 of 122 at East and 97 of 122 at West. Both plants missed the
85–95% range in opposite directions. A majority of cases clearing on or
before an upper date cannot establish that the date is well calibrated.

The generator has only 40 equally likely combinations of dispatch and
inspection noise. Even with its systematic component known, the best
constant median residual has expected absolute error of 36 / 40 days.
Coverage jumps from 34 / 40 to 39 / 40 on consecutive days. See
[the finite calculation](../tools/sensitivity.py). These limits describe
this generator alone. A new test would need fresh, independently held
orders and a useful signal available before the decision. Preserve issue
times, original predictions and subsequent recording times, then compare
against all simple controls again before considering operational use.
