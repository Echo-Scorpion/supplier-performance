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
