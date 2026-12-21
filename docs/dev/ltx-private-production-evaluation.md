# Private LTX production comparisons

The Model lab's **Private video comparison** panel runs an existing approved
adapter against the exact LTX-2.5 base through canonical media jobs. This is a
serving prerequisite for the [dataset curriculum](ltx25-dataset-curriculum-plan.md).
It runs no optimizer, registers no trained version, and completes no technique
or quality/release gate. A completed pair does not demonstrate an improvement.

The first real web pair passed on 2026-12-18. Both native five-second MP4s were
retained, decoded, downloaded through authenticated application routes and
opened in browser players. See the [verification report](../verification/ltx-private-production-20261218.md)
for measured timings, the preserved first failed attempt and qualification limits.

A [fresh December 21 comparison](../verification/ltx-native-verification-20261221.md)
passed on the separately approved **GPU 0 rank-8 profile**, including all nine
agent calls, both native videos, browser delivery and original cleanup. Its
runtime pins explicitly select physical GPU 0; the older setup and GPU 4 profile
described below retain their original scope. Expanded adapter support is
documented in [expanded private serving](ltx-expanded-private-serving.md).

The original private profile supports the S00 rank-4 `outer_qv` adapter: 32
factors across 16 targets. Other ranks and target sets need separate serving
qualification before they can use this path.

The fixed profile is two 5-second 480p, 16:9, seed-42 MP4s with identical prompt,
reference, component pins and sampler settings. The private adapter has strength
1.0 in both production stages. The runtime verifies every selected factor's
mapping, shape and actual loaded bytes, then records actual weight patching in
both stages. Unknown or skipped targets fail the candidate. The unchanged
ordinary Story runtime remains independently installed.

Both variants retain 30 first-stage joint audio/video steps, BF16, the exact
official distilled second-stage adapter and the ordinary native crop/encoding
checks. Stage two refines video and preserves stage-one audio; `--refine-audio`
is not enabled. Changing this policy needs a new separately compared profile.
Legacy version-one preparation and validator helpers remain available for
their original CPU contracts; the dashboard operation uses explicit version-two
command normalization and a single parent admission.

All seven application agents participate in nine canonical Qwen jobs: master
plan, three developers, master execution decision, three verifiers, final
master decision. Their instructions are separate versioned files under
`agents/model_lab`. Developers and verifiers each form a parallel application
wave; GPU admission controls actual execution concurrency. Text runs on A100 0;
video runs on A100 4. No other physical devices are admitted.

Only the baseline media job is admitted first. The candidate is admitted after
the baseline's signed completion, full MP4 decode, CUDA drain, exact prior
profile restoration and retained asset publication. Both variants and their
budget are frozen before the first admission. Cancellation, withdrawn sources
and uncertain acknowledgements retain the original attempt for status, drain
and restore. They never create replacement generations or release an unresolved
GPU hold. Retention purges target this runtime's original native attempt.

## Operator setup

Restore the exact licensed base components, pinned clean upstream checkout,
original Story base image, database and two-A100 installation using the
[LTX setup](ltx25-local-setup.md) and [rebuild guide](GPU_REBUILD.md).
Git contains source, recipes and sanitized verification records. Model files,
adapters, private purpose/rights records, signing keys and database backups
remain separate private operator inputs.

Build an independent runtime, with an offline CPU import check:

```bash
.venv/bin/python -m infra.gpu.private_ltx_evaluation build \
  --area /absolute/new/private/build-directory
```

Create a new owner-private adapter store for this runtime. Stage its **stopped**
cell using `infra.gpu.private_ltx_evaluation stage --help`: supply the deployment
root, weights directory, image record, adapter store and physical-GPU4 UUID.
Staging publishes a private client configuration without starting a model.
It preserves the original Story and training cells and their approval stores.

Use `infra.gpu.private_ltx_approval --help` to prepare the pair from actual
training result, intent and drain/restoration receipt files. Supply the current
campaign, historical source-adapter campaign, a new approved-pair ID, matching
host weights/upstream checkout, an original prompt, private noncommercial-purpose
record and bounded credit, storage and execution ceilings. Preparation verifies
the complete snapshot and copies the adapter into the new runtime's store. It
does not admit jobs, start models or manufacture human review.

Set `TULSHE_PRIVATE_LTX_RUNTIME_FILE` to the staged client configuration and
`TULSHE_MODEL_LAB_PRODUCTION_CONFIG` to the prepared authority document in the
existing private runtime environment. Explicitly register the immutable pair
identity with `services.api.model_lab_production.register_approved_pair`, using
the authorized workspace/operator. Reusing an ID for changed settings, runtime,
adapter or ceilings is rejected. Reissue the original pilot's evaluation
attestation and model-preparation inventory after the reviewed host source
change, then restart the managed application services. Do not modify an admitted
experiment's frozen configuration.

## Dashboard use and verification

Sign in as an authorized editing operator, select the workspace, verify the
local test identity where applicable, and open **Model lab**. Choose the approved
private pair and explicitly confirm its displayed limits. The browser sends
only `request_id`, `approved_pair_id` and `expected_head_epoch`; it cannot supply
paths, commands or runtime credentials. A lost acknowledgement leaves a
status-only request that survives reload. Ordinary production identity and
moderation qualification remain separate deployment requirements.

Admission checks the complete frozen ceiling against eligible available
credits and remaining workspace/member spending limits before any agent work.
The largest individual media job must fit the per-job limit. This creates no
parent credit hold; each canonical child rechecks its own current controls.
Unrelated spending or changed authorization can therefore still stop later work.

The existing experiment view shows all seven roles and canonical job status.
Baseline/candidate previews are real retained MP4 assets, served through normal
workspace authorization, encryption, moderation, expiry and source withdrawal.
The browser verifies each download's checksum before displaying a video player.
Historical artifact reads do not grant fresh generation authority.

The experiment also shows each canonical video job's actual status and a
circular activity indicator while work is in progress. Completed video
measurements come from authorized job records: pipeline wall time, duration,
frame count, dimensions and codec. Pipeline wall time includes verification,
loading and encoding; it does not measure physical GPU occupancy or USD cost.

For operator verification, `services.model_lab.production.validate_completed_pair_v2`
binds the one actual browser POST to trusted canonical parent/child receipts,
nine completed model jobs across all seven roles, pinned-key native signatures,
each host custody journal, both-stage adapter application and full actual MP4
decode. It keeps quality/release qualification false. HTTP/browser mocks prove
UI behavior only; native acceptance requires completed GPU outputs and these
independent retained receipts.
