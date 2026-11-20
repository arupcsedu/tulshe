# Backend and web implementation scope

The current user instruction makes backend implementation and verification through
the web client the active scope. iOS/Android builds, device lifecycle, store-native
presentation and APNs/FCM delivery are excluded from this pass. Shared generated
contracts can still receive backward-compatible fields; no native client build is
required by `make web-ci`.

The original 193-row audit remains a historical, whole-product assessment. Its
45 partial rows include mobile acceptance, physical fleet targets, human review
and vendor credentials as well as source gaps. A browser pass cannot turn those
different evidence requirements into a whole-product production pass.

The [current reconciliation](../../artifacts/verification/requirements/current-requirements.md)
updates all193 IDs without changing that historical record. It retains wider
capability gaps, independent qualification and native-client exclusions, even
when the source for a bounded local profile is implemented. Its dated runtime
observation also distinguishes the stopped GPU cells from preserved output proof.

The later scoped execution and exact results are in
[implementation status](implementation-status.md),
[verification](verification.md) and
[the browser evidence index](../../artifacts/verification/web-backend/README.md).
The route inventory matches all110 running OpenAPI operations:88 map to tested
web workflow families,2 are implemented external checkout/portal surfaces awaiting
configuration, and20 are explicit native or service boundaries. A workflow pass
does not claim every authorization permutation was clicked in a browser; the
backend regression suites cover those separately.

| Backend family | Web entry and verification boundary |
| --- | --- |
| Identity and tenancy | Provider sign-in/recovery/linking/OTP, account sessions, workspace creation/switching, invitations, role changes and support approvals |
| Projects and assets | Project history/branches, upload integrity/quarantine, multipart pause/resume after context death, preview/seek/captions, checksum and signed-receipt download, expiry renewal, deletion and derivative revocation |
| Billing and admission | Server-priced plans/credits, pending purchases, verified history/restore, spend limits and one Create; staff-only local canonical event simulation exercises confirmation, replay and reversal without vendor secrets |
| Jobs and research | Authorized deep links, SSE/snapshot recovery, Stop/cancel, durable results and separate charge states; bounded source-backed reports, evidence views and document export |
| Reusing original inputs | Scoped retained text/research prompt, model and parameters; explicit new draft or research version, fresh quote and immutable parent-job lineage; writer permissions, retention, source withdrawal and project scope are rechecked |
| External model protocol integration | Operator-owned disabled profiles, reviewed cost floor/paid funding, current transfer facts, typed five-tool MCP boundary and strict canonical publication. Mocked actual protocol shapes and browser playback/settlement verify the local integration; real supplier execution remains disabled |
| Native model workers | Explicit compatible text/image/music/speech/effect/video/research profiles; source/runtime pins and bounded inputs remain checked at quote, admission and dispatch |
| Conditioned video | Explicit image/master selection, exact source references/consent, native conditioned private worker, output lineage and source-bound expiry; unsupported/unpriced profiles remain unavailable |
| Dedicated private cache | Workspace-bound explicit model, immutable deployment/profile pins, trusted namespace, measured reuse, synchronous deletion fence and durable drain/reset/retirement |
| Training and release | Staff-only bounded synthetic training, independent registration/evaluation, warm cells, canaries, pause/resume and rollback; music mechanics is a separate two-step profile with no serving promotion |
| Operations and safety | Staff session plus fresh verification, route controls, held-result decisions with evidence, supplier reconciliation, durable action recovery/cancel, writer epochs and bounded encrypted backup/key-inventory drills |

Staff routes under `/v1/admin/` are a server-owned BFF. Browser state never receives
service, vendor, registry signing or encryption keys. Every request checks the
current account/session, fresh verification and current server staff role. The
ordinary composer remains Texts / Images / Music / Videos / Research, Auto or an
explicit compatible model, difficulty, and one Create action.

Bounded local staff actions use stable idempotency keys and a PostgreSQL queue.
Only one action runs at a time. Dispatch rechecks authorization, a heartbeat
extends its lease, and interrupted ambiguous actions fail without automatically
starting another training attempt. Backup verification restores into disposable
targets; it never overwrites the live database or registry. Real fleet load,
live restore/key retirement and independent human promotion attestations remain
operator workflows with their existing commands and recorded evidence.

Use [the local identity runbook](runbooks/local-web-identity.md) for the TLS issuer
and recovery mailbox. The owned PostgreSQL regressions are
`services/api/test_admin.py`, `test_auth_browser.py` and `test_conditioning.py`;
independent browser/integration evidence is recorded under
`artifacts/verification/web-backend/`.

Real Stripe/provider/store credentials, permissioned model licenses, managed
KMS/cluster identities, independent language/quality reviewers and an 80-/152-GPU
failure/load environment cannot be supplied by a web client. Their adapters,
negative paths and local mechanics can be tested here; their external
qualification must retain the exact missing prerequisite and remain disabled
where applicable.

The exact native audio-conditioned profile is now priced at180 local engineering
credits and has an actual browser output. The explicit Wan performer candidate
has a225-credit tariff, exact1024×704 reference geometry, original PCM excerpt
and purpose-bound subject-rights record. Its early PNG preparation failure and
CPU text-encoder timeout were retained and refunded. A GPU-T5 attempt reached8/40
steps before its600s deadline. The3000s profile then completed80 native forward
calls but failed strict final output decode; all four failed admissions released
900 credits. CPU reproduction identified5.000s video versus4.864s AAC caused by
`-shortest`; a Wan-only explicit5s mux passes strict validation with0ms drift.
Original failed bytes were purged and are not retroactively reclassified. The
fixed runtime preserves40 steps and the input/model pins. Its fresh job
`job_cf71b290becf4fa9b08e1ce67a959438` passes full browser playback/download SHA,
source/rights lineage and225-credit settlement with zero held. Independent strict
decode confirms1024×704,80frames/16fps and both streams5s with0ms drift. This
single approximately45-minute engineering run does not qualify model quality,
lip-sync or the fast-video SLO. See
[ADR0008](decisions/0008-bounded-long-native-execution.md).
LTX remains
disabled without its permissioned model/license prerequisites. None of these
profiles becomes eligible for Auto or production from a local mechanics pass.
