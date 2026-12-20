# Scientific LTX campaign control

The scientific dispatcher is separate from engineering qualification. The registered GPU 0 probes and exact cooperative-resume comparisons establish specific engineering configurations; they do not approve camera metrics, dataset independence, human quality or redistribution. Scientific dispatch defaults off.

The existing dashboard execution endpoint exposes actual blockers, the immutable engineering registry, seven versioned role instructions, operator budget bounds, frozen validation and final allocations, and original run IDs. Request bodies contain identifiers and narrower budgets only. Local authenticated registrars load signed, content-addressed operator proofs. The browser cannot supply proof paths or completion flags.

## Operation and recovery

- `GET /v1/model-lab/curriculum/campaigns/{campaign_id}/execution` returns readiness and budget limits.
- `POST .../runs` accepts `{request_id,matrix_digest,comparison_ids,device,budget}` and a stable `Idempotency-Key`.
- `GET .../runs/by-request/{request_id}` observes a lost admission acknowledgement without a second POST.
- `GET .../runs/{run_id}` includes original attempt IDs, native action identities and events.
- `POST .../runs/{run_id}/cancel` accepts an empty object. Native workers cancel, observe actual drain and retain custody evidence.
- `POST .../runs/{run_id}/resume` accepts only `{expected_config_sha256}`. Only a blocked run awaiting typed results or validation selection may continue untouched pending comparisons. Configuration, original deadline, reservations, completed actions and uncertain intents are never replaced.
- `POST .../final-runs` accepts `{request_id,matrix_digest,budget}`. The server selects the validation winner; callers cannot select a candidate, seed or heldout path.
- `GET .../assessments`, `GET .../assessments/{target_id}` and `POST .../assessments/{target_id}` expose canonical independent-review assignments. Operator self-review, weak authentication, changed bindings and rewritten submissions fail.

`python -m services.model_lab.campaign_worker --worker-id UNIQUE_ID` claims persisted once-only runs. The optional managed service is enabled explicitly by the deployment operator. A lost coordinator lease is status-only uncertainty, not permission to replay model calls.

## Dashboard controls

Open **Model lab → Dataset campaigns → Kubric-5D Tiny → Full campaign execution**.
The registered engineering table remains visible when scientific admission is
blocked. Seven role instructions, qualified comparisons and finite validation
budgets come from the authenticated execution endpoint.

**Continue pending comparisons** appears only for an original blocked run
awaiting typed results or validation selection. It submits the exact original
configuration digest; the server rechecks its deadline, completed results,
unresolved actions and authority. It does not restart completed native actions.
An uncertain continuation keeps its own account/workspace-scoped identity and
uses GET-only status recovery.

**Start frozen held-out evaluation** requires separately computed server
readiness, all thirty canonical comparison records, matched final training
seeds and the frozen final protocol. Its request contains only a stable request
ID, matrix digest and the already registered final budget. The server selects
the validation winner and held-out schedule. Lost acknowledgements retain the
same original request; recovery verifies the run ID, request identity and final
operation before removing that uncertainty.

Open **Independent campaign assessments** with each independent reviewer's own
account. Choose a server-created immutable assignment, inspect the bound design
evidence or load the blinded A/B previews, then enter your own decision and
attestation. Blinded scores begin blank and accept equal values. Preview bytes
are bounded and checked against canonical MIME, size and SHA-256 metadata.
Downloads stay on the configured API origin, reject redirects and abort when
account/workspace context changes. Revoked reviewer eligibility removes notes,
private evidence and object URLs immediately.

Human notes, scores, prompts and media URLs are not stored in browser session
storage. Only the original assignment/request identity is retained while its
acknowledgement is uncertain. A successful POST is confirmed through the
account-scoped canonical assessment receipt before the UI clears that marker.
Refreshing after a lost acknowledgement never resubmits a human assessment.
The campaign operator cannot self-review. Source-packet reviews remain under
their separate **Independent source review** control and do not substitute for
later design, output-quality, safety or release decisions.

These controls do not supply missing reviewers or qualified scientific results.

## Frozen work and budgets

A matrix contains all four baseline controls, 24 technique recipes and two conditional repeats. Every validation sample and registered inference seed appears in the complete Cartesian schedule. Controls generate baseline outputs without applying an adapter. Repeats select the largest independent-scene validation mean primary gain, with lexicographic trial ties, then train the selected recipe with seeds 43 and 44; the original screened candidate remains seed 42. Selection never uses heldout outcomes.

A matrix binds actual dataset and official-validation imports, case settings, recipe definitions, current scientific dependencies, exact native calibration coverage, dispatcher and private-serving source/runtime pins. A two-update engineering profile cannot admit a larger training recipe. Every concrete repeat alternative needs exact calibration coverage or a future separately qualified scaling method; no scaling assumption is currently implemented.

Operator-approved private engineering pairs may carry `budget_calibration_scope_digest`, derived from the preregistered power request. Only the trusted parent can copy this scope into its actual agent/media job quotes. This allows canonical calibration before scientific admission without relabelling an engineering result as a technique outcome. Missing pipeline/GPU telemetry still blocks the corresponding budget components.

The total campaign budget explicitly earmarks `final_protocol.budget`. Validation requests share only the remaining `validation_budget`; final admission uses its earmark and the unchanged cumulative total. Reservations include failed and uncertain actions. Credit commitments count all comparison agents, all baseline/control and candidate media parents, and actual media quotes. Native operations count training and media operations. Storage reservations include complete training snapshots, outputs, bounded adapter copies, reference assets and retained/delivered media copies. Pair storage admission commits in a separate transaction before any filesystem writes; another connection must observe the exact reservation before copying or persisting bytes.

Conservative defaults are finite. An operator may configure `TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE` as a private JSON file with exactly:

```json
{"schema_version":"ltx-campaign-server-caps-v1","limits":{"max_wall_seconds":604800,"max_native_operations":100000,"max_storage_bytes":2199023255552,"max_credits":500000}}
```

The hard parser limits are 90 days, one million native operations, 64 TiB and 100 million credits. A changed caps file invalidates original authority; no request silently increases spending. The default 100,000-credit ceiling cannot cover a representative full matrix: at two inference seeds, the protocol reserves 9,600 fixed comparison-agent credits plus 36,000 per validation sample. Three samples require 117,600 before final evaluation. A larger explicitly approved finite cap and a fully funded frozen budget are prerequisites.

`pair_budget` freezes `max_execution_seconds`, `max_storage_bytes` and `retention_days` (1–30). Admission checks actual workspace retention and the original run horizon. Expired artifacts cannot be silently declared valid for later review.

## Actual agents and native lane ownership

Three developer model jobs execute in parallel, followed by the master decision and native work; three verifier model jobs execute in parallel on bounded immutable receipt summaries, followed by master review. One bounded feedback round is possible, at most 16 actual canonical agent jobs per comparison. Every call has a persisted quote, job, credit ceiling, scope and decision digest. Models cannot grant human, metric, rights or release approval.

The approved local planner is frozen as `text-qwen35-9b`; its cold preparation metadata is checked before parent admission. The owned planning lane activates only its exact cold GPU 0 text profile, releases it after canonical agent jobs terminate, and drains it before native training/media custody. It never resumes the explicitly paused 64K research capability, evicts an unrelated service or touches the historical GPU 4 fault.

## Evidence and remaining scientific prerequisites

Typed results resolve original retained parents, children, artifacts, settings, methods, adapter/config lineage and actual independent human submissions. Final selection requires all 30 comparison records and the two matched repeat lineages. Heldout admission commits exposure of all 200 publisher test scenes before the importer can read the archive. Final source audit and independent source/timing review must cover actual imported fingerprints without cohort reselection.

Release requires at least 200 matched final media pairs, 300 current critical-safety cases, three independent reviewers, qualified endpoint methods and actual cost/quality regressions within 10%, except a separately authenticated cost exception. Finance certificates and usage exports are authenticated independently; credits, executor wall time and container device assignment are not operating cost or measured GPU time. Release rights and publisher receipts are separate from noncommercial private-research permission.

The current primary-camera v3 diagnostic fails qualification. Its 960 retained observations remain visible and cannot grant admission. Current human source approvals are zero. Official source independence, a powered measured cohort, separately qualified prompt/temporal methods and official-domain applicability, exact full-recipe resource calibration, genuine allocated-GPU telemetry, authentic pricing/usage, qualified safety outcomes, independent quality reviews and eventual release rights remain real prerequisites. This implementation does not manufacture those records or report T0–T9 scientific completion from engineering probes.
