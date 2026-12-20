# Campaign pipeline metadata preflight

`GET /v1/model-lab/curriculum/campaigns/{campaign_id}/execution` includes
`pipeline`, schema `ltx-campaign-pipeline-readiness-v1`. It reports ten ordered
stages from source review through release or a documented no-release decision.
Each blocker assigns an operator, developer or independent reviewer and a
bounded action. Links are fixed same-campaign GET views; they never submit work.

This is a canonical metadata preview. `admission_granted` and
`release_qualified` are always false. The original POST/native admission and
typed registrars still revalidate current source, human authority, proofs,
capacity and budgets atomically. GET does not reopen media, query providers,
start models, resolve artifact bytes or acquire admission locks. Session and
membership checks remain real. Effective purchased plan metadata is projected
using SELECTs without updating the entitlement cache.

`stages[].status=complete` means matching current-head/current-validator
records with intact content digests and the stage's metadata links. It is not
a fresh external proof validation. Stale authority/head evidence is counted
separately. An archived or unknown canonical head blocks every stage and
snapshot closure while preserving recorded publication/no-release facts.
Scientific records, attempts and budget units each have a 2,048-row
inventory ceiling; a truncated inventory blocks the preview. Measurement payloads,
private paths, credentials and raw proofs are never returned.

`matrix` reports the four T0 controls, 24 screening configurations, R01/R02,
and T0–T9 family counts. Completed results must reference their original
completed attempt and unchanged config, effective recipe and receipt. Repeats
must use the validation-selected trial and seeds 43/44. Final metadata links
F01 to its frozen selection, before-read admission, source audit, original
completed attempt, at least 200 paired media, 300 scoped safety cases, three
reviewers, endpoint thresholds and actual USD measurements. This preview does
not substitute for the registrar's deeper unit, issuer, artifact and human
reverification.

An improved final outcome needs current redistribution rights, independent
release review, authenticated published delivery and a registered publication.
A negative or inconclusive final outcome needs its bound no-release report.
`publication_recorded` preserves an authentic recorded publication fact even
when expired rights block current closure. `closed_if_current_snapshot` is
separate from a new permission to release.
An expired cost exception likewise remains bound to the original final outcome
and publication fact. When server record timestamps are present, the exception
must predate or match the final record and remain unexpired at that time.
Current expiry separately blocks any new release permission; the original
quality thresholds are unchanged.

The first-budget full-comparison and critical-case coordinator calibration
bootstraps remain developer gaps: collectors behind funded scientific work
cannot establish their own first budget. The separately approved private-pair
coordinator and independent scanner bootstrap are implemented. They still need
authentic matching approved inputs, exact prospective budget/profile scopes,
current required provider and canonical receipts; a profile alone never counts.
The scanner bridge also requires `budget_calibration` authority. Paired and
critical-safety case coverage remain distinct; both are needed for the complete
campaign case phase. Before a first budget exists, progress uses only one
unambiguous scope among current typed calibration/statistical-design records.
Unknown or conflicting scopes are explicit blockers, and progress grants no
funding. Qualified applicable
primary, prompt and temporal measurement implementations remain separate
requirements. Engineering videos, diagnostic camera gains and decoded unknown-K
observations cannot supply those qualifications.

Pure checks:

```sh
/raid/arup/tulshe/.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/api/test_model_lab_pipeline.py \
  services/api/test_model_lab_campaign_readiness.py \
  services/api/test_model_lab_campaign_contracts.py \
  services/api/test_model_lab_campaign_final.py
```

Run `services/api/test_model_lab_pipeline_owned.py` only through the existing
`tests/verification/owned_postgres.py` custody wrapper, using a fresh private
output directory, its nonce-owned loopback `cpu_qa` database and exact cleanup.
Do not point the tests at the app database. The five tests prove real SQL
READONLY blocked paths, purchased-plan projection, a labelled synthetic
qualified activation preview, current-head checking, and unchanged POST
atomic fencing. Synthetic qualifications are test inputs, never registrations.
The fixture transaction additionally rejects row/advisory locks and all writes;
the underlying PostgreSQL transaction is REPEATABLE READ READ ONLY.
