# Campaign revisions and held-out data

Dataset campaigns have immutable versions and one canonical head per workspace
and dataset. A corrected caption/import or a new experiment after an
inconclusive result needs a new version. Previous receipts, packet bindings and
reviews remain available as history. New versions begin without qualification
receipts or inherited model-quality claims.

## Web workflow

In **Model lab → Dataset campaigns**, expand **Correct or restart this campaign**,
enter a 20–2,000-character reason, then select **Create corrected campaign
version**. A current staff account, workspace editing membership and recent
identity verification are required. The request compares the displayed head
epoch with the server's canonical head.

Running or uncertain native work, occupied controller/device locks, maintenance
and fault markers block a version change. This operation does not stop services,
clear GPU fences, run a model or charge credits. Finish and reconcile existing
work first. No earlier or later open stage can be bypassed.

The UI removes old current evidence after a successful acknowledgement or a
stale-head refusal. An uncertain acknowledgement remains status-only. Refresh
recovers the original request through current/history metadata or the exact
workspace-scoped by-request lookup; it never repeats the POST or replaces the
current head with a historical response. The latest twenty versions are listed;
older immutable requests remain recoverable.

The endpoints are:

- `POST /v1/model-lab/curriculum/campaigns/{current_id}/revisions`, with a stable
  `Idempotency-Key` and body `{request_id, expected_head_epoch, reason}`.
- `GET /v1/model-lab/curriculum/campaigns/by-request/{request_id}` for read-only
  recovery in the current workspace.

The database enforces a linear parent chain and monotonic head transitions.
Missing, stale or partially published heads cannot fall back to an older closed
campaign to unlock another dataset. Training admission and local proof writers
recheck the head; signed native activation also binds its epoch and source.

## Immutable source packets

Packets are copied into a private, content-addressed per-campaign archive and
bound by dataset/packet/ZIP digests. GET requests use that binding and never
adopt a different global packet. A new version does not inherit an old packet or
its human assessments. Source reviews of archived campaigns remain readable;
new submissions to superseded campaigns are refused.

For an existing imported campaign predating migration 053, a trusted operator
uses `services.api.model_lab_curriculum.pin_review_packet_for_campaign` inside
the normal database transaction, providing workspace/operator IDs and explicit
`expected_packet_digest` and `expected_zip_sha256`. It checks and copies the
same verified bytes, is idempotent and appends a binding/audit record without
rewriting the old import receipt. Existing private runtime attestations must be
renewed when their bound source changes.

## Cohort and exposure helpers

`services.api.model_lab_cohorts` provides local operator helpers only:

- `register_final_cohort_from_file` binds a private `ltx-final-cohort-v1`
  selector to campaign ID, head epoch, dataset manifest/import, the test JSONL
  checksum and sorted whole source-group IDs.
- `register_heldout_exposure_from_file` binds a private
  `ltx-heldout-exposure-v1` document to that cohort, current epoch and dataset,
  with purpose `final_evaluation` and `recorded_before_read: true`.

These functions read checksum-pinned JSON/JSONL metadata. They do not open a
referenced video, image or camera array. Prior train/validation designations are
conservatively ineligible as fresh final data across versions; group IDs and
source metadata fingerprints prevent caption/manifest changes from resetting
known exposure. A recorded final exposure remains spent across later versions.
Technical ingestion hashing/decoding is distinguished from semantic evaluation.
This does not establish complete perceptual or unseen-object isolation.

The future canonical evaluator must commit its exposure record before opening
sealed content. These helpers do not perform evaluation, establish statistical
power or qualify a release. The canonical external-data training/production web
workflow still requires its separate admission and evaluation qualification.
The initial Kubric campaign has no real final-cohort declaration or exposure.
