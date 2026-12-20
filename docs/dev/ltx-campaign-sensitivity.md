This offline tool makes conditional planning assumptions explicit while the canonical scientific prerequisites remain incomplete. It imports the existing exact scheduler and power formulas. It reads only a bounded JSON request containing metadata identifiers and declared hypothetical values; it does not read training data, sealed test media, receipts, keys or models.

Run from the repository root with the project Python environment:

```sh
.venv/bin/python -B -m tools.ltx_campaign_sensitivity --template --output /tmp/ltx-sensitivity-request.json
.venv/bin/python -B -m tools.ltx_campaign_sensitivity --request /tmp/ltx-sensitivity-request.json --output /tmp/ltx-sensitivity-report.json
```

Each output is created exclusively with mode 0600. An existing file is preserved. Use a fresh filename for each scenario. The template lists the publisher's 200 validation and 200 test scene identifiers as prospective metadata; listing an identifier does not establish an authenticated import, independence, freshness or permission to read test media.

Every report explicitly sets `freeze_allowed`, `budget_approved` and `quality_qualified` to false. It includes hashes of this tool and its two count/power helper source files, alongside the canonical schedule policy and matrix digests. These are reproducibility pins for planning software, not a calibrated runtime or qualified model closure.

The default report reproduces the current exact schedule: four baseline-only T0 controls, 24 screenings and two validation repeats; 26 training actions and 30 comparisons. With 200 validation groups, one camera and one generation seed, validation requires 11,200 video requests, 6,000 parents and 54,480 model-agent calls. Its quote floor is 3,609,600 application credits. Including 200 final pairs, 368 independent reliability pairs and a worst-case all-allowed 300-case safety cohort gives 4,089,260 credits. These are application quote contracts, not operating costs, actual charges or complete funding. The template cannot authorize this workload.

`phase_wall_assumptions` starts with every phase unknown. To explore a hypothesis, supply a row with `unit_scope`, `coverage`, `low_seconds`, `high_seconds` and an `assumption_id`. The tool's `wall_assumption(schedule, phase, ...)` function creates the exact required shape. Bounds are always labelled hypotheses. A comparison-coordinator hypothesis must cover the full registered grid, 16 outer agent calls and one training action; a single-case coordinator interval cannot replace it. Evaluator hypotheses cover up to two outputs with primary, prompt and temporal scoring for each. Ordinary media moderation belongs inside the media request scope; critical-case scanners are separate. Training hypotheses explicitly assume applicability to any selected exact configuration. No such applicability is verified by this tool.

The output keeps known hypothetical subtotals separate from unknown phases. Any required unknown phase makes the nominal additive total null. A phase with no planned units contributes zero because no calls are scheduled, not because missing measurements are zero. Inclusive coordinator intervals overlap nested work; their conservative sum is not observed elapsed time. Training-host wall includes CPU and idle time and cannot be substituted for the controller's reserved-device interval, kernel time or USD cost. Complete campaign wall remains unknown even if every nominal phase range is declared: independent calibration, failure/retry/recovery, human waiting and actual pricing are unresolved.

The power table holds the primary endpoint's expected gain at 10 percentage points, the required lower confidence bound above 5 points and the central 95% interval. At assumed independent scene-level variance 0.09, the normal approximation requires 283 groups for power 0.8 and 379 for power 0.9. A 200-scene final cohort does not meet those particular conditional targets. This is not a universal impossibility result: the true variance is unknown, the approximation is conditional, and the separate distribution-free count is a sufficient bound rather than a necessary bound. More cameras, seeds, outputs or reviewers do not increase independent scene count. This primary-only sensitivity does not qualify all endpoint gates or establish joint power.

The canonical system still needs a qualified applicable primary/prompt/temporal evaluator with an executable closed bundle, authentic scene-level pilot variance, source/timing/independence and statistical human reviews, a genuinely fresh preregistered cohort, exact training/configuration calibration, measured inclusive comparison/case overhead, independent engineering scanner calibration and complete resource/cost evidence. The existing scoped critical-case scanner producer is available only inside a legitimately admitted final stage; it does not bootstrap the first funded campaign. This tool supplies none of those receipts and never freezes a cohort or approves a budget.

Verify the pure offline behavior:

```sh
.venv/bin/python -B -m pytest -q -p no:cacheprovider tools/test_ltx_campaign_sensitivity.py services/api/test_model_lab_budget_schedule.py tools/test_ltx_cohort_design.py
```
