# How to read the evidence

## Buyer and quality

The [reference contract](../SPEC.md) governs the three-file input. Keep an exact textual ID per release, including separately released portions of a blanket order. Use immutable, globally unique receipt IDs. Confirmation and receipt origins include physical CSV row spans. Identical repeat confirmations retain their separate references and do not multiply the order. A conflicting due date on the same confirmation day stops the review.

`promise-v1` uses plant-local calendar days with order day zero. Freeze history at the **first physical arrival**. Use the earliest and last confirmations strictly before that day. With no arrival use all supplied confirmations. Even timestamped extensions apply this day rule for score compatibility. Later updates remain in the evidence and can inform a prospective estimate. An update after the freeze cannot change the score. Correcting the underlying evidence explicitly can.

The score counts one active, physically complete release with an eligible promise once. Each eligible release contributes a Boolean to each numerator. A cancelled, open or missing-promise release has two null decisions in that precedence order. A zero denominator means no score. Counts always precede rates. First clearance, last physical arrival completing the line and full clearance are independent elapsed durations. Missing clearance stays unknown. An inspection delay alone can never change the two delivery decisions.

For P1, 6 pieces clear on day 4 and the final 4 arrive on day 8 and clear on day 10. The original date on day 6 misses 4 pieces. The frozen day 8 misses none. A later move stays visible outside the score. The result is **0 original met, 1 frozen met, 1 scored**. At the end of day 8 an eight-piece requirement lacks two cleared pieces.

The follow-up queue is separate from the score. Through January 15 in [case 02](../examples/02-held-and-open/), P2 has 3 physically on time and 3 awaiting clearance. P3 has 2 of 8 arrived and cleared. The pair gives **1 original met, 1 frozen met, 1 scored**, with P3 excluded as open. Both commitments have matured on both releases, so each separate due view has 2 releases, 1 miss and 6 late pieces. The current outstanding figure is also 6. If P3 later completes, outstanding becomes 0 and its late pieces at the deadline remain 6. Never combine the two due populations into one denominator.

For an active release, arrival bias is full physical arrival minus the due day. A positive value is late. A late quantity counts ordered pieces absent on the due day. With an incomplete release and no closed cutoff for that day the late quantity remains unknown. For a complete release before a future deadline it is already zero. No default cutoff reads the computer clock.

`review-v1` keeps strict decisions, references, confirmation roles, receipt portions, follow-up, exclusions and quantities together. The timestamped view also groups releases with identical supplier, part, unit, quantity, plant, inspection category and expedite status. It publishes the group counts and the sample size of each known duration. Receipt and clearance times use completed milestones of active orders, including orders without a comparable promise. Missing times never enter the median. Small samples and open orders can bias these descriptive times. Use the dedicated forecast comparison for prospective claims.

For a release with both an overdue open balance and a hold, purchasing owns
the outstanding commitment. The review keeps the quality follow-up visible
beside it. Cancelled releases have no active demand, even when items still need
disposition. The historical quantity gap in the export describes unreceived pieces.

During restatement a correction can move an arrival to a date after the requested
cutoff. The related correction chain remains in the event history as evidence.
An event marked `outside_cutoff` contributes no quantity to that earlier balance.
Unrelated future events and corrections recorded after the knowledge cutoff stay
out of the review.

## Planning and production

The [25-piece case](../scenarios/pack-and-hold.json) uses pack revision A-12. Three whole 12-piece packs cover demand with 11 extra. The two-pack multiple adds another 12, for 4 packs and 48 ordered. Keep the actual order quantity for physical scoring. A mismatch with the computed minimum is a review finding. A later pack revision cannot reinterpret a historical receipt.

| Event | Cumulative arrived | Cumulative cleared | At gate | Held | Reserved | Free | Station |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Thursday after inspection | 36 | 24 | 0 | 12 | 0 | 24 | 0 |
| Friday 15:30 | 48 | 24 | 12 | 12 | 0 | 24 | 0 |
| Tuesday 08:00 booking | 48 | 24 | 0 | 24 | 0 | 24 | 0 |
| Tuesday 08:30 clearance | 48 | 36 | 0 | 12 | 0 | 36 | 0 |
| Tuesday 08:40 reservation | 48 | 36 | 0 | 12 | 12 | 24 | 0 |

The 15:00 cutoff is exclusive. Monday is a known holiday. Tuesday 08:00 establishes receiving eligibility. The separate booking and clearance events are essential. Counts are **0 original met, 1 frozen met, 1 scored**. The Press requirement is one short even though 36 have cleared. A reserved job still needs a station handoff. The [return example](../scenarios/pack-and-return.expected.json) separately tests the difference between gross history and remaining stock. A [dated calendar variant](usage.md#a-holiday-announced-after-arrival) shows a later announcement.

A lot must reconcile after every event.

`arrived = at_gate + held + rejected + returned + free + reserved + delivered`

`received` on a release means gross physical arrival. `booked` on a lot means it has entered receiving. `cleared` is lifetime gross release from inspection and can include returned stock. The CSV `waiting` field is the gross difference between received and cleared. In timestamped work use the live stock buckets for net questions. Rejection and return remain identifiable events. A return does not reverse the first arrival or create a new purchase obligation. Use a separate replacement release. Cancelled stock is excluded from planning pools. Reconcile any prior reservations before cancelling.

Check reservations at the cancellation instant. Suppose cancellation is recorded
at 08:45 and a reservation for 12 is released at 08:50. A 09:00 review must still
flag the invalid cancellation. If both events occur at 08:45, release runs first
under the [event order](usage.md#timestamped-supply). The cancelled release then
supplies no new allocations.

A job first keeps its own reservations and actual deliveries. The remaining quantity competes for compatible free stock at the same plant, in earliest need order and then by exact job ID. Earlier jobs keep even a late assignment. The current review describes present free stock. `short` in a scenario includes late and unsourced pieces at the stated deadline. Assignments are a calculation that consumes each unit once in that scenario. Only a confirmed delivery against an existing job reservation can set `material_ready`. `station_by_need` separately records whether full delivery occurred by the deadline. It stays null before the deadline if incomplete. These fields describe material only. The production system owns permission to run.

## Scenarios and uncertainty

`options-v1` compares waiting against alternative actions using the same initial commitments, reservations and demand. Declare future supplies from held, at-gate or outstanding quantities. Do not add booked stock twice. Every forecast in this section is a what-if assumption. Arrivals must admit receiving before the assumed available time. An optional finite `quality_slots` list requires every projected quantity to consume capacity at its declared plant and release instant. The remaining quantity of a split keeps its original slot. Forecasts cannot create an actual clearance or station event.

A transfer deducts free pieces at the origin before adding hypothetical destination supply. A split or expedite replaces part of the original outstanding supply. An inspection action draws only from held quantities. A reschedule changes the order used for assignment and then rechecks every original deadline. See the [four-job example](../scenarios/compare-options.json). Advancing Monday alone is ineffective. A transfer makes job 44 short. Moving the start dates leaves four short on the original schedule. Advancing both balances prevents four late pieces without displacing another job.

For each option the assumed gross benefit in cents is the reduction in shortages on the **original** dates multiplied by the cost per short piece and the assumed probability of success in basis points divided by 10,000. Round to the nearest cent with ties to even, then subtract the full action cost. Failure is assumed to return to the baseline. A positive net value and no new job shortage are both required for review priority. Costs use one caller-selected currency. Re-run alternatives at different prices and probabilities before relying on an assumption. This calculation is neither a causal treatment effect nor an instruction to act.

For the [30-of-100 case](../scenarios/quantity-review.json), 35 arrived and 20 cleared. The ten missing pieces can come from inspection. In the [capacity comparison](../scenarios/quality-options.json), a rush arrival at 13:00 misses noon. Ten inspected by 11:00 cover the requirement in that projection and yield 10 × 30 × 0.8 − 35 = 205 assumed net units. The current job remains ten short until new evidence arrives.

## Forecast definitions

A `history-v1` row describes information at one decision per release and a separately dated outcome. `arrival` and `usable` refer to the **requested cumulative quantity**. For the full-line target this is the whole release. Use the accepted latest date known then. A future revised promise cannot be substituted for a historical one. The caller must preserve that history. The analyzer can only validate the supplied dates. Repeated snapshots of one release cannot become independent training examples.

The default shadow method uses earlier decisions with the same stock unit, supplier, expedite status, inspection process and a comparable order size and threshold fraction. Quantity groups use powers of two and four threshold bands with a separate full-order flag. Prefer the same part, plant, calendar quarter and moved-promise status. Relax quarter or revision before falling back to part and plant. Only explicitly matching part families or supplier groups allow broader comparisons. Different plants never supply the shadow estimate. The displayed cohort and outcome counts reveal the fallback.

Mask outcomes with later recording dates. An open release contributes a lower bound, never a fictitious completion. Before delivery use residual days from the latest due date to arrival and to full clearance on the same historical releases. Discard precedents that had already arrived at the equivalent wait. After arrival use clearance delays from the documented arrival and condition on the current wait. At an intraday cutoff, day-level historical labels are admitted only through the previous closed plant day. Do not use a restated history as an original forecast. A new receiving window later than a required date or an estimated clearance blocks an impossible forecast.

The product-limit estimate updates remaining probability by multiplying by `(at risk − completions) / at risk` at each observed time, removing censorings after same-day events. Report the first dates reaching 50% and 90% clearance probability. A supported median can coexist with an unknown P90. The alternative nearest service date can be one day earlier when it is closer to 90% and estimated coverage is at least 80%. It never replaces the raw P90 in validation. A prediction by a calendar day gives no assurance for an earlier hour.

Default minimum support is 20 observed comparable outcomes beyond the current wait. Where 36 or more are available, a median change of at least two days in the latest 12 against the preceding 24 suspends the estimate. A forecast can also abstain on incompatible data, unobserved tails, conflicting estimates or a missing obligation. Censoring and selection can still bias results. Expedited and ordinary orders stay separate. No procedure automatically chooses a planning parameter or changes the supplier verdict.

An open truck forecast uses the known schedule from the projected arrival day.
For example, when arrival is projected for January 12 and receiving is closed
January 12–15 followed by a weekend, January 18 is the first possible booking.
A historical estimate of clearance on January 14 is withheld, along with its
probabilities. The opening must fit both the need date and the estimated median
clearance. Even when the median is January 18, the January 14 request cannot
use a 40% probability derived from 12 of 30 older releases. The analyzer
abstains because earlier arrival is uncertain and the projected truck cannot
be booked by then. A January 18 request can still receive an estimate.
An opening on a forecast day is only a lower bound because the arrival
hour is uncertain. A rejected or returned quantity cannot count as awaiting
inspection. Report any shortage of free pieces separately.

### Observed time and production calendars

Measure elapsed supplier and clearance days between plant-local dates. A Friday
order that arrives on Tuesday after a Monday holiday took four calendar days.
Wednesday clearance makes five. A production planner may count different
working days for a particular shift. Keep the original dates, the calendar
revision and that scheduling calculation separate. If a second order has one
of two pieces outstanding, both completion durations for that order remain
unknown. Its partial receipt stays visible and the order stays open. Neither
the completed order's lead time nor a forecast changes the second order's
status, reservations or inventory parameters.

### Rolling and frozen evaluation

Rolling evaluation forecasts each decision from earlier decisions and outcomes
recorded by then. An earlier test order can inform a later one once its outcome
is known. For a fixed comparison, set `calibration_start` before `holdout_start`.
The estimator then uses only decisions and labels recorded **before**
`calibration_start`. Open observations remain censored at that same boundary.
Each query can still use its own known facts, such as a documented arrival.
Use the same trusted, deterministic strategy throughout a comparison.

Issue calibration forecasts from `calibration_start` through the inclusive
`calibration_issue_end`. The latter defaults to the day before `holdout_start`.
A gap after the last issue allows time to observe those outcomes. Decisions
in that gap count as follow-up rows and enter neither fit nor test. Labels
recorded on or after `holdout_start` cannot change the chosen comparison or
calibration. The final period includes decisions from `holdout_start` through
`through`. A later result can resolve an open prediction when replayed with
a later observation cutoff. It cannot train another prediction in this period.

For each matched forecast the signed error is the observed clearance date
minus the predicted date. Select the simple control with the smallest sum of
absolute errors on the same full releases. Ties favor fewer false ready calls,
then the [declared order](../supplier_performance/evaluation.py). Lock that
choice on calibration only when at least 50 full forecasts have outcomes and
none of the issued full forecasts remain unresolved. Always report the
strongest control found on the final releases separately. That retrospective
comparison is the harder test for improvement.

The advisory correction groups full forecasts by plant, supplier, part, unit,
order-size band, inspection process, expedite status and whether the material
has arrived. Each group independently needs at least 50 matched forecasts
and no unresolved issued forecasts. A pending order can therefore block the
pooled control choice while a different plant has a usable comparison.
Partial requests, abstentions and already observed outcomes do not enter
the fit. Inspect them in `calibration_records`.

For every method, add its lower median signed error from the earlier group.
Constrain adjusted dates to the day after the decision or later and to the
forecast arrival median or later when available. Keep all eleven raw controls
and their eleven adjusted variants in the comparison. On the same supported
cases, a second upper date adds the signed error at one-based rank
`ceil(0.90 × (n + 1))` to the raw shadow median, bounded below by the adjusted
median. It requires a raw P90. The before and by counts expose how many
clearances fall on the boundary day. This trial makes no probability or
coverage guarantee. Only the original forecasts enter the numeric checks.
No adjustment is sent to the planner, applied to stock or used to score a supplier.
