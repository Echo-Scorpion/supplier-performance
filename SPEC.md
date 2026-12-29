# CSV contract · Supplier promise and usable stock

**Question.** Did the supplier meet the commitment, and how long until production could use the whole line? Compare the original and revised promises against physical completion. Report inspection delay separately.

## Input files

Use UTF-8 CSV with headers. Keep IDs as exact text. One row in `lines.csv` means one purchase line or one separately released portion of a blanket order. All dates are plant-local ISO calendar dates. Use elapsed calendar days with order day zero.

| File | Fields | Rule |
| --- | --- | --- |
| `lines.csv` | `line, ordered, qty, state` | Stable line ID, order day, positive integer pieces, `active` or `cancelled`. |
| `promises.csv` | `line, confirmed, due` | History of accepted promises. Sort by confirmation day. Multiple conflicting entries for one line on the same day require review. |
| `receipts.csv` | `receipt, line, qty, arrived, usable` | Each row covers a single quantity with one arrival day and optional day of clearance. A blank usable day means those units are still waiting. |

A receipt must name a known line. Receipt IDs are unique across the file. Reject duplicates before doing arithmetic. Reject clearance before arrival. Stop and diagnose unknown lines, invalid dates, nonpositive counts or total receipts above ordered quantity. These examples contain no returns, disputed counts or over-deliveries.

## Calculation

1. Group by line. Count each line once even when it has several receipts. Preserve the **first arrival** as the point where promise history freezes. For lines without receipts, use all supplied confirmations. The first and last confirmations strictly before first arrival supply `original_due` and `frozen_due`. Ignore same-day confirmations because the example has no clock time to establish priority. A missing promise stays null.
2. `first_usable_days` is the elapsed days to the earliest known clearance of any positive quantity. `complete_receipt_days` is the elapsed days to physical completion. `complete_usable_days` is the elapsed days until all ordered units are cleared. Missing milestones stay null. A line can be physically complete while inspection is pending.
3. In order of precedence, exclude a cancelled line as `cancelled`, incomplete physical receipt as `open`, or a complete line lacking an eligible promise as `no_promise`. Use null for `excluded` on scored lines. Retain known milestones. Excluded lines have null for both outcome flags.
4. For scored lines compare the full physical arrival day to each due day. Equal counts as on time. Emit Boolean `met_original` and `met_frozen` on each line. An original miss stays visible after a revision.

## Result

Return `status = ok`, integer `scored_lines`, integer counts `met_original` and `met_frozen`, plus `lines` ordered by text line ID. Each line includes `line`, the three durations, the two promise dates, two flags and exclusion. A zero denominator means there is no score. Show counts and exclusions in any display.

For supplied invalid cases emit only `status = invalid`, `code` equal to `before_arrival` or `duplicate_receipt`, and `receipt`.

## Worked review

P1 opens January 1. Six units clear on January 5. Four more arrive January 9 and clear January 11. This one line contributes 4 days to first usable, 8 days to physical completion and 10 days to full usability. The original January 7 promise was missed. A January 9 promise accepted before the first shipment was met. A further change recorded January 6 cannot retrospectively improve the score.

For receiving windows, dated corrections, reservations and returns, use the separate [timestamped input](docs/usage.md#timestamped-supply). These events do not change the three-file contract.

## Command-line contract and verification

Read the single directory argument in [the worked command](README.md#try-a-moved-promise). It may be an absolute path containing spaces. Use only the files in that directory. Preserve the inputs. The directory name has no domain meaning. Emit exactly one UTF-8 JSON object on stdout. Send human diagnostics to stderr. Expected business findings and documented invalid packets produce their specified JSON with exit code zero. Unknown file, shape or runtime failures outside this profile should return a nonzero exit and a useful diagnostic.

`python verify.py` checks readability, including paired files, CSV shape and duplicate JSON keys. `python verify.py --run python app.py` runs the implementation separately on fresh copies of all 6 input sets. Object key order is immaterial. Field presence, values, JSON types and array order must agree. The harness checks input preservation. The 30-second per-example allowance applies only to this tiny acceptance suite.

Two useful regression checks are splitting a six-piece receipt into two three-piece receipts with distinct IDs and identical dates, and clearing a receipt on its order day. The split must preserve the outcome and denominator. Same-day clearance has zero elapsed days.

The [examples](examples/) and [expected answers](expected/) cover selected cases. They do not establish full correctness or business approval. Document the assumptions behind any extension.
