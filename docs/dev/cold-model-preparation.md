# Main-app model preparation

This feature is default off. Its original scope is public Qwen3.5 9B plain text
and FLUX.2 Klein two-reference image, both on physical A100 0. An optional explicit
BF16 Qwen3.8 27B 64K plaintext profile adds its own installed cell, tokenizer and
validated authority. Its third inventory entry is required only while that
profile is explicitly enabled; disabled 64K does not prevent either original
preparation path. Other profiles, Maya speech and unavailable LTX are excluded. It does not change qualification,
Auto routing, prices, quotes, job dispatch, credit holds or source access rules.

The catalog stays read-only and keeps cold models unavailable. Eligible cold
options expose a separate preparation descriptor and can be selected explicitly.
The primary action becomes **Prepare model**. The user waits for readiness, then
clicks **Create** separately. A ready response/reload never creates a quote or
job. Existing prompt/files remain in the composer; no prompt/assets are sent to
the preparation endpoint. Quotes and admission still validate every input,
source right, retention bound, model pin and balance and now use a fresh exact
health probe for these registered profiles while this feature is enabled.

POST `/v1/model-preparations` accepts only `{capability_id}` and an original
Idempotency-Key. Ordinary session/CSRF/workspace writer authentication applies.
Same user/workspace/key/body returns one original receipt; a changed body is409.
GET `/v1/model-preparations/{id}` is scoped to the original user/workspace and performs no lifecycle work.
A preparation reserves/spends0 credits and calls no inference endpoint.

039_model_preparations.sql stores immutable request/profile/inventory identity
and a once-only activation token/intent. Bounds are one live request/workspace,
16 globally,8 accepted requests/workspace/hour, FIFO,5minute queued expiry,
15minute client waiting limit and30second readiness grace before a different
preparation may switch the profile. Existing controller startup/Docker/drain
bounds remain authoritative. A slow/unknown hardware outcome is never killed or
replayed to meet a UI timer: status becomes uncertain and keeps the original key.

The dedicated `model-preparation` service uses the trusted main deployment env,
DATA_ROOT=`/raid/arup/tulshe/.data`, PostgreSQL127.0.0.1:55432 database/user`tulshe`
and a pinned live system_identifier. Tenant requests cannot supply a DSN, data
root, controller key, image, cell or arbitrary model. Isolated stage databases
are deliberately rejected for real activation: all GPU 0 admissions must belong
to the authoritative main DB. CPU/fake/owned-PG controls do not qualify activation.

API and consumer lock workspace before the preparation queue and writer fence,
then recheck original request identity under the queue lock. Completion audits
hold their workspace before the writer lock too. The worker holds a session advisory lock and the existing controller exclusive
lock. It preserves the exact controller activate preconditions (status/applied
attestation, installed profile, allowed device, foreign allocation and fault
checks), acquires its existing admission_maintenance+authoritative idle gate,
THEN commits the original activation intent. It calls unchanged activate_owned,
which retains all peer-stop, actual physical drain, readiness and post-stop fault
checks. A job arriving before the maintenance gate leaves preparation queued,
without an activation token or hardware action. Fresh operator flags, membership,
rights, inventory and global DB identity are checked again at handoff/publication.

A worker lost after intent commit may only attest the exact original installed
cell and genuine live health, checking maintenance/fault custody both before and
after the successful health probe, then finish
ready. Otherwise it reports uncertain; no second start/stop/activation occurs.
Unknown maintenance/fault markers are retained. Operator reconciliation is
required before another lifecycle attempt when original custody is uncertain.
There is no tenant unfence/reconcile endpoint or silent new key on failure.

## Operator setup and qualification

Root performs all real DB, services, browser, controller and GPU operations.
The implementation author used only offline/fake controls. Keep the preparation
feature disabled until independent source review, owned DB checks and main-app
qualification pass; do not treat these controls as actual hardware evidence.

1. Apply the reviewed patch/migration and run required checks after the current
   native window closes. The optional service is registered but not started by
   default. Existing financial rows, grants and fixtures remain unchanged.
2. Establish coherent main runtime settings in private `.data/runtime-env.json`:
   the approved two-A100 profile, existing main DB/data root, enabled exact text
   and pair configs, and `TULSHE_MODEL_PREPARATION_ENABLED="0"` initially.
   Existing Maya flag remains0. No gated weights/download or external call is
   part of this feature.
3. With `TULSHE_MODEL_PREPARATION_OPERATOR=1`, run:
   `python tools/model-preparation.py --write-inventory /raid/arup/tulshe/.data/model-preparation/inventory.json`.
   This uses Docker GET/SQL SELECT only, verifies actual installed cells and
   writes one new owner-private inventory atomically without overwriting unknown
   files. It stores public pins/cell fingerprints, source hashes and main DB
   identity, never credentials or prompts. Use a new filename for a replacement
   inventory and publish its path coherently through operator settings.
4. For qualification, explicitly set the preparation flag1 in the main runtime
   file and process environment, refresh affected services coherently, and start
   `python tools/dev-services.py start model-preparation` (or the trusted wrapper
   `python tools/model-preparation.py --watch`). The API and consumer require
   both process and current private main-file enablement. A fresh flag withdrawal
   stops new handoffs even in an older consumer process. Inventory binding excludes
   this one rollout flag but includes model flags/runtime paths and DB/data identity.
5. Through the normal Alice web composer, select cold pair, click Prepare model,
   observe queued/preparing/ready and only then Create availability. Verify no
   quote, job, inference, reservation/journal or wallet change from preparation.
   Repeat for cold Qwen9B. Verify original-key recovery after lost preparation ACK,
   queued expiry, a racing admitted job, worker loss/observe-only recovery,
   controls/rights/flag withdrawal, source/cell/config mismatch, foreign work and
   persistent fault/maintenance refusal. No existing active work may be evicted.
   Use only existing funded fixtures if an additional inference is separately
   needed; loading/readiness qualification itself needs no generation.
6. Preserve receipts/SQL/controller/actual GPU 0 evidence and rollback readiness
   to the expected text0/video4 layout through existing root-owned operations.
   Keep default off until this real main-app qualification is complete.

No preparation intent authorizes a quote, reserves capacity/credits, licenses an
unavailable model or changes source rights. Production quality, actual operating
costs, human accessibility and external integration acceptance remain separate.

The optional 64K path uses `text-qwen38-27b-64k-bf16`, profile
`qwen38-27b-64k-bf16-v1`, controller key `research64k-bf16`, and the separate
`TULSHE_RESEARCH64K_BF16_RUNTIME_FILE`/token selectors. Both operator and process
flags must enable it, and its public authority must already validate. Preparation
never qualifies a model. The inventory also binds the exact public profile digest.
Readiness checks its real model health and the independent tokenizer's 65536
context. Standard 32768 tokenizers, schema/tool/cache variants and FP8 aliases
cannot substitute. Existing accepted body/key recovery and unknown-activation
rules are unchanged. See [installation and acceptance](public64k-main.md).
