# Local development and testing

The source brief is `docs/tulshe-dev.md`; the design PDF and its numerical
conflicts are recorded under `docs/dev/decisions/`. Development uses local Git
`main` in `/raid/arup/tulshe`. No remote or public release is configured.

## Current deployment and GitHub

The [November23 implementation and verification report](two-a100-github-20261123.md)
records the actual migration, 212/212 independent configuration checks and the
completed clean-checkout local CI on `20a261e`: 2027 Python passes, 17 skips,
7 deselections, 22 public journeys, 305 web units/build and 2 Chromium checks, plus
contracts, migrations and requirements. Its [source-bound receipt](../../artifacts/verification/github-ci/accepted-source.json)
confirms all 1559 source hashes unchanged and owned-service cleanup. Local Python
was 3.12.3; the workflow's hosted 3.12.12 runtime has not been run. GitHub publication
and its first remote Actions result remain pending; later changes are docs/evidence only.

The November23 configuration uses **A100 0 and A100 4 only**, with one explicit
cold runtime profile per device. The twelve canonical model containers have been
reconfigured and are stopped while the separate `ragbench_engine` allocation
occupies the available GPU memory. Follow [two-A100 activation](two-a100.md)
after those cards are free. Model availability follows actual runtime health.
The November20 output receipts remain historical engineering evidence.

[GitHub publication](github-publication.md) gives the account sign-in and private
repository creation/first-push commands. The committed **Push CI** workflow runs
on every push and pull request; [CI scope and reproduction](github-ci.md) explains
the isolated test environment. Its hosted CPU checks use fresh isolated services;
physical models and credentials-dependent qualification remain separate.

## Test from your own machine

Forward the private server ports over SSH, using your existing server account:

```sh
ssh -N -L 5173:127.0.0.1:5173 -L 8000:127.0.0.1:8000 -L 18443:127.0.0.1:18443 -L 18025:127.0.0.1:18025 arup@73.251.38.252
```

Then open **http://localhost:5173** locally. Keep that SSH session open. The Vite
proxy sends API requests to the server and the second forward supports signed
artifact URLs. Sign in with the displayed development fixture account. Create has
Texts, Images, Music, Videos and Research, Auto model selection, difficulty and an
optional compatible override. After activating the image cold profile, select Images and Create to generate a real PNG.
There is no Review button. All prices in this staging instance are provisional
engineering credits. Do not expose the development fixture login publicly.

Use Alice for the ordinary Creator workspace. For backend administration, sign
out, choose **Local operator**, open **Staff**, choose **Verify local staff
identity**, then **Refresh staff status**. Training, registry, cache, route
controls, local purchase simulation, support access and recovery drills use
server-authorized staff actions; service credentials stay on the server.

The profiles verified on November20 can be tested in the same browser after their compatible cold runtime is activated.
Choose **Music**, the song task, then explicitly select **ACE-Step1.5 Turbo ·
two-minute engineering song**. Its duration is fixed at 120 seconds and its maximum
is 100 provisional credits; the existing 60-second profile remains 50 credits.
Quality and production qualification remain open.

Choose **Videos**, then explicitly select **Kandinsky6 · upscaled 720p engineering
video** for the new five-second1280×720 option. It uses225 provisional credits,
accepts a short ASCII English prompt, has fixed settings and allows up to15 minutes
for native execution. The output uses base generation plus super-resolution and
CPU downsampling. Its project asset can also be trimmed and exported through the
existing editor; a separate two-second MP4 reuse proof passes for5 credits. Its main web playback/download/billing/purge canary passes;
production quality and latency qualification remain separate. See the
[upscaled720 runbook](upscaled720.md).

For the private CPU fixture, use **Create → Texts** in Alice’s Alpha workspace
and explicitly select **Private SmolLM2 adapter · local proof** while a one-day
deployment remains available. The November20 proof grant expired on November21;
use the existing Staff qualification action to create a new local fixture grant.
For a missing or expired deployment, open **Staff → Training and releases → Private
adapter deployment**, select the existing original CC0 source release and choose
or enter the existing workspace ID, then **Verify private text model**. Wait for
the action to complete before selecting that workspace’s private model. This privately deploys the already public fixture; it
performs no private-corpus training. Its signed deployment grant expires after
one day. See [the private deployment runbook](private-adapter.md).

The additional forwards support the local TLS identity provider on18443 and
recovery mailbox on18025. Use `localhost` consistently for cookie/callback
origins. The certificate, recovery and real OTP procedure is in
[the local identity runbook](runbooks/local-web-identity.md). Development fixture
sign-in remains available without that provider workflow.

## Existing configured server

```sh
cd /raid/arup/tulshe
.venv/bin/python tools/dev-services.py status
.venv/bin/python tools/dev-services.py start
```

The manager uses ignored `.data/runtime-env.json` settings, detached PID ownership
and private logs under `.data/run/`. It preserves the existing PostgreSQL and model
cells. API is 8000, S3-backed API 8001, web 5173. Workers have separate interactive,
research, image, short-media, long-media, provider and encoding lanes; legacy media
is retained to drain old jobs. Restart only after checking active work. Temporal
has a separate `temporal-interactive` service; its relay/worker commands are below.
The optional `temporal-long-media` service accepts the same opaque dispatch IDs
with server-recorded native execution budgets. Keep a single coordinated owner
for each queued job when switching between the generic and Temporal workers.

The configured instance explicitly enables local FLUX images, Qwen text and stock
speech, ACE-Step music, MOSS effects, Kandinsky short SD video, Wikipedia research
and the explicit trained-model proof. Availability is checked against exact private
health/pins. These staging profiles have not passed full quality/safety/load gates.
Research's live/model options disclose that the bounded question and derived
queries go to Wikipedia; Auto retains its frozen-corpus fixture. External providers,
purchases and push delivery remain disabled until their profiles are qualified.

Videos also exposes explicit reference-conditioned and native audio-conditioned
engineering profiles when their exact runtime is healthy. Wan performer clips
require an exact1024×704 permission-cleared reference and a PCM master excerpt;
the web quote discloses up to50 minutes of local generation and shows measured
native passes while running. The model preserves its40-step preset. These routes
remain outside Auto and do not imply a quality, lip-sync or fast-video SLO pass.

## Bootstrap another local development instance

Linux x86-64, Python 3.12+, Docker and a modern browser are sufficient for the CPU
profile. Bootstrap downloads checksum-checked build tools and dependency pins,
without downloading models or contacting paid services.

```sh
make bootstrap
make db
make sandbox
make api
# Other terminals:
make worker
make web
```

Default PostgreSQL is `127.0.0.1:55432`, database/user `tulshe`, development-only
password `tulshe_dev_only`. Set `DATABASE_URL` for another database. Migrations run
under a PostgreSQL advisory lock. Seeding never resets balances or resurrects
accounts. Never remove a volume to resolve a port conflict.

```sh
export PATH="$PWD/.venv/bin:$PWD/.tools/node-v22.23.5-linux-x64/bin:$PATH"
./tools/compose -f infra/compose.yaml --profile durable up -d temporal objects
.venv/bin/python -m services.worker_control.temporal_worker worker --queue interactive
.venv/bin/python -m services.worker_control.temporal_worker relay
```

SeaweedFS provides S3-compatible storage at `127.0.0.1:59000` with local fixture
credentials `tulshe_dev` / `tulshe_dev_storage_only`. Set
`TULSHE_STORAGE_BACKEND=s3` for the appropriate API/worker process. Uploads and editorial codec work run in a pinned no-egress decoder container;
`make sandbox` builds its public dependencies and exact runtime pin. Deployment
containers use the authenticated private broker described in
`runbooks/decode-sandbox.md`, with no Docker access in the API. Both single PUT
and resumable 5 MiB multipart uploads are supported. Confirmed parts can be
reconciled after reload or an ambiguous acknowledgment. Validated bytes are sealed
away from upload presigns; new canonical objects are envelope encrypted when the
explicit encryption profile is enabled.

Fixture identities are Alice (`user_alice`, Creator owner in `workspace_alpha`),
Bob (`user_bob`, Free owner in `workspace_beta`) and the Alpha viewer. Development
session creation exists only in `cpu-dev`. Web uses HTTP-only cookies and CSRF;
native clients use bearer sessions. Scope headers, stable idempotency keys, exact
quotes and SSE replay semantics are server-owned. Signing out revokes signed
asset links as well as session access.

## Verification

```sh
make contracts
make contracts-roundtrip  # Same canonical vectors in real TS/Kotlin/Linux Swift
make migrations-compat   # Disposable prior-schema databases; source DB untouched
.venv/bin/python -m pytest -q
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
TULSHE_S3_API_URL=http://127.0.0.1:8001 \
TULSHE_TEMPORAL_ADDRESS=127.0.0.1:7233 \
.venv/bin/python tests/verification/q0/run.py
cd apps/web
npm run build
npm test
npm run test:e2e
```

Dependency tests require explicit API URLs/DSN. A skipped lane is not a pass.
Worker-kill/recovery tests require coordination with the persistent worker; follow
that packet's README. GPU/media/research tests are separate explicit bounded
profiles, run serially where they share a GPU or CPU slot. See
`model-compatibility.md`, `docs/research/implementation.md`,
`services/workers/media/native/README.md` and `ml/README.md` for exact commands,
identities and evidence.

Android build/test commands are in `docs/ux/android.md`. Its Linux SDK/JDK/Gradle
are ignored local build dependencies. iOS requires XcodeGen and Xcode on macOS;
portable Swift tests and syntax checks do not establish an iOS SDK build. Actual
store, push, identity recovery and physical-device accessibility have separate
credentials and qualification evidence.

`make ci` runs the default checks (including the offline promotion audit), all
three portable contract languages, real prior-version PostgreSQL migration
compatibility and the offline load-driver suite. It requires the provisioned
Android JVM toolchain, pinned Linux Swift Docker image and database create rights
described in contracts/checks/README.md. Missing tools fail explicitly. This local
CI entrypoint creates no remote repository, pull request or publication, and it
does not substitute portable checks for Apple SDK, device or physical model gates.

Model-load tooling is documented in infra/gpu/TEXT_LOAD.md. Its default command
only inspects a public-fixture plan: live dispatch requires explicit --run,
private credentials and a new durable output receipt. Paired release-gate tooling
is documented in docs/ml-promotion-audit.md; it checks supplied measurements and
signed blinded observations and never promotes a live release. Neither tool's
synthetic tests establish model quality, measured capacity or human review.

## Operational boundaries

Mounted keys encrypt canonical objects, safety reasons and checkpoints; plaintext
media editing/downloads use bounded temporary storage. The cleanup service revokes
and removes expired/deleted bytes, erases terminal prompt/result/event content,
purges private runtime payloads and retains financial IDs, pins and charges.
Account export includes a bounded ZIP of retained prompts/results/events and exact
original asset bytes, using private memory-backed storage removed after delivery.
Projects can copy a saved revision with immutable source lineage and no inference
or credit charge. Research reports export as HTML, Markdown or PDF, preserving
claims, sources and complete provenance.

`services.api.rekey_assets` converts older objects and retries previous-key cleanup;
it reports unavailable/corrupt originals separately without replacing their metadata.
Backups, writer fencing, failover and load-planning exercises are documented under
`docs/dev/runbooks/` and `infra/evidence/p5/`.

Development safety mode is explicit and unqualified. Production readiness also
requires a qualified scanner, managed keys, encrypted database deployment and the
approved region/network/retention policies. Local passes do not grant production
capacity, human quality, legal/account approval or supplier spending authority.
