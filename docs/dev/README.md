# Local development

Read `docs/tulshe-dev.md` in full before extending this implementation. The source
baseline is `aee8dad`; implementation commits are on local `main`. Four agents
worked concurrently with exclusive mutable path ownership. Root owns contracts
and integration; independent QA owns `tests/verification/` and its evidence.

## Toolchain and startup

Linux x86-64, Python 3.12+, Docker and a modern browser are sufficient for the local
profile. `make bootstrap` installs Python pins, Node 22.23.5, Compose 5.7.1 and
FFmpeg 7.0.2 into ignored project directories where the host lacks them, then runs
the web lockfile install. Binary downloads are checksum-checked. No GPU/model,
cloud, storefront or paid-provider call is part of bootstrap.

```sh
make bootstrap
make db
make api
# Separate terminals:
make worker
make web
```

Default PostgreSQL: `127.0.0.1:55432`, database/user `tulshe`, local-only password
`tulshe_dev_only`. Set `DATABASE_URL` for a different database. `make db` reuses the
existing local server if present, otherwise starts the Compose service. Migrations
are versioned SQL applied transactionally under an advisory lock; seeding never
resets wallets or resurrects deleted accounts. Default API/web ports are 8000/5173.

For the manual `python`/`npm` commands below, set the project tools on PATH in
each new shell (the `make` targets already do this themselves):

```sh
cd /raid/arup/tulshe
export PATH="$PWD/.venv/bin:$PWD/.tools/node-v22.23.5-linux-x64/bin:$PATH"
```

| Fixture identity | Workspace | Role / starting entitlement |
|---|---|---|
| user_alice | workspace_alpha | Owner / Creator, 4,000 allowance + 1,000 paid credits |
| user_bob | workspace_beta | Owner / Free, 100 allowance credits |
| user_viewer | workspace_alpha | Viewer, no creation or spending |

POST `/v1/auth/dev-session` exists only under `TULSHE_PROFILE=cpu-dev`. Web uses an
HTTP-only session cookie plus `X-CSRF-Token`; native clients use the returned bearer
session. All scoped routes require `X-Workspace-ID`. Quotes have no wallet effect;
job submission requires a stable `Idempotency-Key`. Replay the same quote/key after
an ambiguous response; changing the body returns 409. SSE uses `job_id:sequence`,
Last-Event-ID, heartbeats, snapshot recovery on 410, and polling fallback.

## Real local dependencies

```sh
./tools/compose -f infra/compose.yaml --profile durable up -d temporal objects
.venv/bin/python -m services.worker_control.temporal_worker worker --queue interactive
.venv/bin/python -m services.worker_control.temporal_worker relay
```

Stop the CPU dispatcher before selecting Temporal. Start workers for each queue
used: interactive, research, media and provider. Encoding/training queues are
declared separately. Relay persists intent and reuses one workflow ID after a lost
acknowledgement. Domain payloads remain in PostgreSQL rather than workflow history.

The local S3 service is SeaweedFS on `127.0.0.1:59000`; its credentials are
`tulshe_dev` / `tulshe_dev_storage_only` for this disposable environment. MinIO's
specified public image was unavailable, so the interchangeable S3 boundary uses
a pinned no-cost SeaweedFS image. Activate S3-backed API/worker execution with
`TULSHE_STORAGE_BACKEND=s3` and matching `S3_ENDPOINT_URL` (default local endpoint).
Signed uploads enter quarantine; accepted bytes are uploaded from the validated
local file to a separate checksum-bound key. A still-valid upload URL cannot
replace a published object. `S3_PUBLIC_ENDPOINT_URL` sets the client-facing origin
when the API runs in Compose. Multipart primitives are implemented in
`services/api/object_store.py`; the current client upload journey uses one bounded
PUT, not resumable multipart transport.

For a fresh full container stack run `make compose`. The current checkout also has
a directly launched PostgreSQL instance, so either use the host commands above or
choose unused `TULSHE_POSTGRES_PORT` and `TULSHE_API_PORT` for a separate Compose
project. Do not remove a volume to resolve a port conflict. Default Compose uses
local object files; opt into the S3 flag explicitly on both API and worker.

## Checks

```sh
make contracts
.venv/bin/python -m pytest -q
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
TULSHE_S3_API_URL=http://127.0.0.1:8001 \
TULSHE_TEMPORAL_ADDRESS=127.0.0.1:7233 \
.venv/bin/python tests/verification/q0/run.py
cd apps/web && npm run build && npm test && npm run test:e2e
```

API URL/DSN are intentionally required for D1 verifier lanes. A skipped test does
not qualify a dependency. The verifier creates isolated synthetic tenants and
independently reconstructs integer journals. The S3 API can be started separately
on port 8001 with `TULSHE_STORAGE_BACKEND=s3`. Stop the persistent CPU worker while
running worker-kill/lease-recovery tests, then restart it for browser journeys.

Android uses its pinned Gradle wrapper, SDK 35, and a complete JDK 17+; see
`docs/ux/android.md` for build/test/emulator commands and local tool locations.
iOS uses `xcodegen generate --spec apps/ios/project.yml`, then Xcode/xcodebuild on
a Mac. See `docs/ux/ios.md` for exact simulator commands. There is no Mac runner in
this Linux environment. Signing, push and store purchase evidence remain separate.

## Enabled behavior and next configuration

Text fixtures really stream and resume; speech/song/effect fixtures are synthetic
stereo tones; videos are real test-pattern MP4 with audio. They establish delivery,
packaging and wallet behavior, without claiming generated speech/lyrics or model
quality. Research is extractive over the versioned synthetic corpus; ask about
solar power for supported evidence, wind for contradictions, or an unrelated topic
for a no-source partial with released credits. No public web search is made.

`python -m ml.pipeline smoke --root /tmp/tulshe-training` performs actual tiny CPU
LoRA optimization, exact resume, evaluation, signed registration, canary pinning and
rollback. It does not train Qwen or qualify pretrained/media training. The MCP
gateway is a private, authenticated allowlist around the local provider simulator;
vendor calls stay disabled. See its README and requirements for protocol commands.

For configured native OIDC, provide `OIDC_ISSUER`, `OIDC_TOKEN_ENDPOINT`,
`OIDC_JWKS_URL`, and `OIDC_CLIENTS_JSON` mapping registered client IDs to exact
redirects. Optional endpoint hosts must be explicitly approved. Native exchange
returns a bearer session; browser sign-in uses server PKCE/state/nonce with
`OIDC_AUTHORIZATION_ENDPOINT`, `OIDC_WEB_CLIENT_ID`, `OIDC_WEB_REDIRECT_URI` and
`TULSHE_WEB_ORIGIN`. Existing email addresses require explicit reauthenticated
identity linking; no email-based merge occurs. Actual issuer configuration, MFA,
step-up, account recovery and provider logout remain live qualification work.

Live Stripe/StoreKit/Play verification, approved SKUs, provider contracts/credentials,
search credentials, exact media weights and runtime qualification, production
moderation/encryption/OTel, native devices and measured fleet/load/DR are unresolved
launch work. They are never inferred from the local sandbox. Detailed per-packet
qualification and exact next actions live in `implementation-status.md`.
