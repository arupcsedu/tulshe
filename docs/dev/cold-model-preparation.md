# Main-app model preparation

The [December 11 native Auto report](composer-auto-native-20261211.md) records the completed expanded 0/4 canaries and current limits.

This feature is default off. The configured two-A100 installation supports nine
exact cold preparation targets, including separately gated conditioning profiles:

| Physical A100 | Capability |
| --- | --- |
| 0 | Public Qwen3.5 9B text, FLUX.2 Klein text-to-image, FLUX two-reference edit |
| 0 | Optional explicitly enabled BF16 Qwen3.8 27B 64K plaintext |
| 4 | ACE-Step song, Kandinsky SD video, Kandinsky native 720p video |
| 4 | Optional Wan2.2 performer S2V and LTX2.5 audio-driven video |

Optional entries are required only while their exact operator flags are enabled.
Other profiles and Maya speech are excluded. WAN requires its reference image,
master audio and performer permission; LTX requires its accepted master audio.
Both remain explicit choices and stay outside Auto. The LTX ninth-profile setup
is documented in [the local LTX runbook](ltx25-local-setup.md), including its
licensed six-component snapshot, isolated image, private port and exact limits.
Preparation does
not qualify models or change prices, credit holds or source access rules. The
original GPU0-only scope remains recorded in earlier verification reports.

The catalog stays read-only and keeps cold models unavailable. Eligible cold
options expose a separate preparation descriptor. Auto selects a compatible
ready native model first, or a registered cold native model. Clicking **Create**
in Auto loads that model, then continues the original request only if its draft,
task, ordered inputs, model identity and displayed terms remain unchanged. This
continuation stays in memory and is consumed before quoting; reloads and unknown
outcomes cannot start a new generation. Changed terms require another deliberate
Create. Native Auto for Texts, Music, Images and Videos never substitutes
synthetic generation fixtures.
Research Auto follows the disclosed live-Wikipedia scope in
[ADR0028](decisions/0028-live-research-auto.md); approved primary collections and
model-assisted research remain explicit, and workspace documents keep their
separate local route.

Explicit cold model selections retain **Prepare model**, followed by a separate
**Create**. Preparation sends no prompt/assets and reserves no credits. Quotes
and admission still validate every input, source right, retention bound, model
pin and balance, using a fresh exact health probe for these registered profiles.

POST `/v1/model-preparations` accepts only `{capability_id}` and an original
Idempotency-Key. Ordinary session/CSRF/workspace writer authentication applies.
Same user/workspace/key/body returns one original receipt; a changed body is409.
GET `/v1/model-preparations/{id}` is scoped to the original user/workspace and performs no lifecycle work.
A preparation reserves/spends0 credits and calls no inference endpoint.

039_model_preparations.sql stores immutable request/profile/inventory identity
and a once-only activation token/intent. Bounds are one live request/workspace,
16 globally, a default of8 accepted requests/workspace/hour, FIFO,5minute queued expiry,
15minute client waiting limit and30second readiness grace before a different
preparation may switch the profile. Existing controller startup/Docker/drain
bounds remain authoritative. A slow/unknown hardware outcome is never killed or
replayed to meet a UI timer: status becomes uncertain and keeps the original key.

Production retains8 requests/workspace/hour. Only `cpu-dev` permits the private
`TULSHE_MODEL_PREPARATION_REQUESTS_PER_HOUR` override: canonical integers8–64
must match the loaded process and validated operator file. This testing host
uses64; invalid or mismatched settings refuse new requests. The policy is bound
to the inventory. Global pending, per-workspace pending, device and credit limits
remain unchanged.

Before switching away from a profile, the consumer waits for acknowledgement of
private runtime payload deletion on that device, including completed jobs, and
rechecks inside maintenance before recording activation intent. An exact pinned
original endpoint can still be restored to complete an older deletion.

The dedicated `model-preparation` service uses the trusted main deployment env,
DATA_ROOT=`/raid/arup/tulshe/.data`, PostgreSQL127.0.0.1:55432 database/user`tulshe`
and a pinned live system_identifier. Tenant requests cannot supply a DSN, data
root, controller key, image, cell or arbitrary model. Isolated stage databases
are deliberately rejected for real activation: all GPU 0/4 admissions must belong
to the authoritative main DB. Both allowed devices have separate readiness grace
records, busy/lease/training checks and fault fences. Work on the other device
does not authorize eviction or change its protection record. CPU/fake/owned-PG
controls do not qualify activation.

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
   and pair configs, optional image/music/video flags and their existing private
   runtime settings, and `TULSHE_MODEL_PREPARATION_ENABLED="0"` initially.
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
   Repeat for cold Qwen9B. For Auto, verify a single Create loads and creates only
   the original task; exercise the configured image/song/video targets on 0/4.
   Verify original-key recovery after lost preparation ACK,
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

The explicit conditioned additions use `video-wan22-performer` /
`wan22-performer-v1` and `video-ltx25-audio` / `ltx25-audio-v1` on physical4.
Migration043 registered WAN; migration044 registers only the LTX ninth pair.
Their preparation flags are `TULSHE_WAN_PREPARATION_ENABLED` and
`TULSHE_LTX_PREPARATION_ENABLED`, matched between canonical private settings and
the loaded processes. Each target also needs its exact enabled conditioned
runtime configuration, installed-cell identity and fresh source-bound inventory.
These additions do not retroactively expand the historical canary denominators
in earlier reports or establish a completed native LTX generation/quality result.
