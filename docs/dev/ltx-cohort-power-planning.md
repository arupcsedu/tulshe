# Offline Kubric cohort and workload planning

`tools.ltx_cohort_design` produces a deterministic **draft** from
metadata and explicit statistical assumptions. It reads no dataset, weights or
database and starts no models. It cannot authenticate a receipt, seal a cohort,
admit training, waive the [curriculum](ltx25-dataset-curriculum-plan.md) gates or
qualify a release. `--request-freeze` is always rejected. A populated receipt
digest or a declared reviewer count is still unverified input.

The current Tiny import has a provisional 15-scene test selection. The template
retains that count, leaves all variances and proof references missing, and
declares zero source reviews and operational requests. Those defaults describe
an incomplete planning scenario, not new observations or a frozen cohort.

## Run the planner

From the project root, choose new output names; existing proposals are never
overwritten:

```bash
mkdir -p .data/cohort-planning
.venv/bin/python -m tools.ltx_cohort_design \
  --write-template .data/cohort-planning/request-v1.json
# Edit this metadata-only request with declared assumptions and evidence hashes.
.venv/bin/python -m tools.ltx_cohort_design \
  --request .data/cohort-planning/request-v1.json \
  --output .data/cohort-planning/draft-v1.json
.venv/bin/python -m pytest -q tools/test_ltx_cohort_design.py
```

Supply available and planned **independent scenes**, not frames, views, seeds or
reviewer totals. Keep each scene's related examples together and predeclare an
equal-scene-weight aggregation. Validation-only variance records must describe
that unit and score. Baseline variance alone does not identify paired-difference
variance: candidate covariance and the assumed alternative matter. A zero sample
variance is not proof of a zero population variance and is rejected.

The fixed planning endpoints are the curriculum's central 95% lower confidence
bounds: primary gain above 0.05 with a target of 0.10; blinded preference above
0.50 with an explicitly hypothetical 0.60 alternative; and three separate
noninferiority bounds above -0.05 with hypothetical zero change. These alternative
values are planning assumptions, not measured improvements. Preference ties count
as half a win. Three reviewers per pair help review validity but do not create
three independent scenes.

## Conditional normal approximation

For a scene-level score with variance `v`, expected mean `mu` and required lower
bound `m`, the planner uses:

`n = ceil(v * (z_(.975) + z_(power))^2 / (mu - m)^2)`.

This is the known-variance normal lower-bound calculation; it is not a
finite-sample guarantee for estimated variance or a clustered t-test. The
underlying normal sample-size calculation is described by
[NIST](https://www.itl.nist.gov/div898/handbook/prc/section2/prc222.htm).

For **one binary paired outcome per independent scene**, difference `D=C-B`
has `Var(D)=q-delta^2`, where `q=Pr(C!=B)` and `delta=E[D]`. The resulting
sensitivity for target gain 0.10 and lower bound above 0.05 is:

| Assumed discordance | Assumed difference variance | Groups for marginal 80% power | Groups for marginal 90% power |
| --- | --- | --- | --- |
| 0.10 | 0.09 | 283 | 379 |
| 0.25 | 0.24 | 754 | 1009 |
| 0.50 | 0.49 | 1539 | 2060 |
| 1.00 | 0.99 | 3109 | 4161 |

These are conditional calculations, not measured Kubric discordance. They do
not infer the variance of a multi-view scene average. Fifteen groups do not
meet these proposed designs; that does not prove every conceivable narrower
claim or lower-variance design impossible. The actual campaign needs qualified
measurement, a justified alternative and independent design review.

## Distribution-free sufficient sensitivity

For independent group scores of range width `w`, the Hoeffding lower confidence
bound has radius `w * sqrt(log(1/a)/(2*n))`, with `a=.025` for the lower tail of
a central 95% interval. Requiring the observed mean to clear both that radius
and its power-tail deviation yields the sufficient condition:

`n > w^2 * (sqrt(log(1/a)) + sqrt(log(1/(1-power))))^2 / (2*(mu-m)^2)`.

This follows from the two one-sided bounded-mean tails in
[Hoeffding's inequality](https://people.eecs.berkeley.edu/~bartlett/courses/281b-sp08/13.pdf).
No population variance is needed for this sensitivity, but independent bounded
groups and the assumed expected margin are still needed. It is conservative:
not meeting a sufficient bound is not proof that a smaller design cannot work.

Marginal 80% power for each of five gates does not imply 80% probability of
passing all five. The planner also allocates total failure probability
`beta_total/5` per endpoint and reports each sufficient size; taking their maximum
gives a joint-power sufficient design by the union bound, without assuming the
five endpoints independent of one another. Their groups must still be
independent across scenes. The actual release CI method must be registered
before test access; this tool does not change the existing method.

## Separate operational reliability

With zero candidate-only failures in `n` independent identically distributed
matched requests, the exact binomial upper endpoint is `1-a^(1/n)`. The lower
playable-probability endpoint with all successes is `a^(1/n)`. This is direct
binomial-tail inversion, consistent with the
[NIST exact binomial interval treatment](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm).

| Zero-event scenario | One-sided 95% bound, a=.05 | Central 95% interval endpoint, a=.025 |
| --- | --- | --- |
| Candidate-only failure probability at most 1% | 299 matched pairs | 368 matched pairs |
| All candidate outputs playable, lower bound at least 98% | 149 candidate trials | 183 candidate trials |

Candidate-only failure means candidate fails while its baseline succeeds. This
event probability conservatively upper-bounds candidate-minus-baseline failure
risk; it is not a general exact interval for the net paired difference. These
counts assume **zero** observed events. Failures need a different exact or
registered cluster-aware analysis; this module does not supply one. Choose and
register interval tails before the cohort; do not switch from central to
one-sided after observing results.

Repeated requests in one correlated run are not automatically independent
binomial trials. Stratify the workload and account for run/host/time correlation.
A per-cluster any-failure variable bounds a cluster probability, not an unequal
cluster's request rate. Do not relabel cluster counts as request counts. No
zero-variance bootstrap is used, and semantic scenes cannot be multiplied by
operational repeats.

## Conditional workload and budgets

The reference serving pair measured 447.27s baseline and 435.18s candidate
pipeline wall time, 210,208 and 207,132 MP4 bytes, and 630 application credits.
The [native record](../../artifacts/verification/ltx-private-production-20261218/native-serving.json)
covers one five-second 480p, no-reference S00 rank-4 pair. Pipeline wall includes
verification/loading/rendering/encoding; credits cover that application's full
workflow. Neither measures physical GPU occupancy, CPU evaluator time, USD cost
or other configurations' latency/storage ceiling.

The template's 24 screening configurations, one checkpoint each and two final
training-seed repetitions yield 26 candidate-checkpoint evaluations. At fifteen
scenes, one prompt/seed/profile each, that is **390 paired comparisons / 780
videos**, conditionally 95.60 pipeline hours, 162,762,600 output bytes and 245,700
virtual credits. This omits agent, queue, drain/restoration and training time;
it assumes no baseline reuse. It is a scenario estimate, not an approved budget
or guaranteed runtime. Three reviews per pair would require 1,170 assessments.

Standalone T0 literal/structured/reference controls must be separately enumerated
in `standalone_control_pairs`; the template has zero and explicitly reports this
omission. A count of 24 configurations plus two repeats does not prove the
complete T0–T9 ablation schedule fits. Operational pairs are added separately;
central-95 zero-event planning for 368 extra pairs would bring this example to
758 pairs / 1,516 videos, without increasing the fifteen semantic groups.

The planner compares declared ceilings with its conditional estimates, reports
unknown training/CPU/GPU/USD costs, and never raises a ceiling, truncates the
matrix or admits a job. In particular, a declared 50,000-credit ceiling is below
the example's conditional 245,700-credit estimate. That requires a reviewed
redesign/budget decision, not an automatic credit grant. A complete candidate
schedule, checked runtime profiles, measured costs and an execution envelope
are prerequisites to actual admission.

No draft is registered with the campaign. Trusted receipt validation, current
head/epoch, stage-wide leakage/exposure checks and immutable registration still
belong to the existing campaign registrar and independent verifiers. Missing
source/timing review, a failed camera metric, unknown variance or unapproved
budgets continue to block training/release. Later datasets remain locked.
