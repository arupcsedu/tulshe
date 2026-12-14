# Private external text models through MCP

The text MCP backend connects an operator-approved OpenAI-compatible chat model
to three private versioned tools: `model.capabilities.v1`, `text.generate.v1`
and `generation.status.v1`. It uses the pinned `mcp==1.21.0` SDK, authenticated
Streamable HTTP and the existing bounded MCP session lifecycle. The server binds
only `127.0.0.1`; it is an operator/service boundary, separate from web model
selection, customer job admission and credit settlement. This implementation
does not add external models to Auto selection.

## Prerequisites and private configuration

Run commands from the repository root using its existing virtual environment.
Install dependencies through the repository's documented environment setup;
`services/provider_gateway/requirements.txt` records the MCP/Pydantic pins.
Use an approved model account, endpoint and handling terms. A hosted supplier
requires its own API key; do not reuse the MCP service key as a supplier key.
No credential values belong in Git, command-line arguments, reports or prompts.

Create an operator-owned directory and a dedicated random MCP key:

```bash
umask 077
mkdir -p /absolute/private/mcp-text
.venv/bin/python - <<'PY'
import os, secrets
path = '/absolute/private/mcp-text/service.token'
descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(descriptor, 'w') as stream:
    stream.write(secrets.token_urlsafe(48) + '\n')
PY
```

Replace the example directory with a real private absolute path. Provision the
supplier key through the local secret store as an owner-only regular file, for
example `/absolute/private/mcp-text/provider.token`. Do not paste the key into a
terminal command. Profiles and keys must be regular files, owned by the service
user, with no group/world permission. Keep the state directory private too.

Write a private `profiles.json` using the following shape. Every value here is an
example: choose the actual approved model ID, endpoint, response model aliases,
region, retention policy and a future expiry. `base_url` includes the API version
prefix; the adapter appends `/chat/completions`. HTTPS uses normal certificate
verification. Redirects, environment proxy settings and automatic retries are
disabled.

```json
{
  "schema_version": "1.0.0",
  "profiles": [
    {
      "id": "approved-text",
      "label": "Approved external text model",
      "model_id": "operator-approved-model-id",
      "response_model_ids": ["operator-approved-model-id"],
      "base_url": "https://approved-provider.example/v1",
      "api_key_file": "/absolute/private/mcp-text/provider.token",
      "allow_loopback_http": false,
      "region": "operator-approved-region",
      "retention_policy": "Actual approved supplier retention terms",
      "max_input_chars": 8000,
      "max_output_tokens": 64,
      "max_calls": 3,
      "max_total_output_tokens": 192,
      "timeout_seconds": 120,
      "response_retention_seconds": 86400,
      "expires_at": "2026-12-15T23:59:59Z",
      "output_token_parameter": "max_tokens"
    }
  ]
}
```

`response_model_ids` must list the exact upstream `model` values allowed in a
response; a provider may report a versioned alias instead of the requested ID.
Use `max_completion_tokens` for `output_token_parameter` only when that endpoint
requires it. `enable_thinking` is optional; when set to a boolean it is sent as
`chat_template_kwargs.enable_thinking` for compatible serving runtimes. Omit it
for providers that do not support that extension. All integer limits are strict:
booleans do not stand in for integers. Unknown profile fields reject startup.

For an already-running trusted private model, set `base_url` to its loopback
OpenAI-compatible API, `allow_loopback_http:true`, and use the model's existing
workload token file if required. An omitted/null `api_key_file` is allowed only
with that explicit loopback flag. This is useful for checking MCP against a real
local model without buying supplier inference; it proves a different connection
from a third-party hosted-provider test. It does not activate or load a model.

The backend supports at most eight profiles. Per profile: prompt limits are
1–32,000 characters, output limits 1–4,096 tokens, calls 1–1,000, timeout 1–600
seconds and private response retention 60–604,800 seconds. The total output-token
budget must cover at least one maximum-sized request. These limits bound calls
and tokens, not supplier fiat cost; verify account spending limits separately.

## Start and discover

```bash
.venv/bin/python -m services.provider_gateway.text_mcp \
  --profiles /absolute/private/mcp-text/profiles.json \
  --state-directory /absolute/private/mcp-text/state \
  --service-token-file /absolute/private/mcp-text/service.token \
  --port 8110
```

In a second terminal, initialize the actual MCP transport and list profiles:

```bash
.venv/bin/python tools/mcp-text.py \
  --url http://127.0.0.1:8110/mcp \
  --service-token-file /absolute/private/mcp-text/service.token \
  --output /absolute/private/mcp-text/discovery.json \
  discover
```

Discovery makes no model call. It returns public profile IDs, model IDs, digest
pins, handling terms and limits, excluding endpoints, keys and credential paths.
Only profiles whose configured expiry has not passed appear. A generation must
fit within that expiry including its timeout. Configuration is loaded at server
startup; restart this dedicated server after intentional profile changes.

## Execute one simple prompt

Review the selected profile's destination/handling terms in your operator
configuration and the matching discovery output, then explicitly invoke it:

```bash
.venv/bin/python tools/mcp-text.py \
  --url http://127.0.0.1:8110/mcp \
  --service-token-file /absolute/private/mcp-text/service.token \
  --output /absolute/private/mcp-text/simple-prompt.json \
  generate \
  --profile-id approved-text \
  --workspace-id operator-smoke \
  --request-id mcp-smoke-20261214-001 \
  --max-output-tokens 32 \
  --prompt 'Reply with exactly: MCP connection verified.'
```

Use a fresh deliberate request ID for a new operation and preserve it. The CLI
discovers the exact profile, binds consent to its immutable SHA-256 and submits
one `text.generate.v1` call. Only a nonempty completed answer with valid
authoritative upstream token usage passes. Evidence includes the MCP protocol
version, request/profile identity, prompt hash, answer, usage and elapsed time.
Keys, endpoint URLs and local paths are redacted; the prompt itself is not saved.
The output file is new, mode `0600`, and never overwrites an existing file. A
discovery result alone does not prove a completed model prompt.

Exit status `0` means the requested connection check completed. Exit `3` means
generation acceptance remains uncertain. Exit `2` means validation,
authentication, tool or connection failure; diagnostics deliberately omit raw
transport details. An expired response with missing text/usage cannot pass.

## Recover an uncertain operation

```bash
.venv/bin/python tools/mcp-text.py \
  --url http://127.0.0.1:8110/mcp \
  --service-token-file /absolute/private/mcp-text/service.token \
  --output /absolute/private/mcp-text/recovered-status.json \
  status \
  --workspace-id operator-smoke \
  --request-id mcp-smoke-20261214-001
```

The client makes one status-only recovery attempt after a lost or uncertain
generation reply and never automatically resubmits generation. The backend
durably records an intent and reserves its worst-case token/call budget before
the single upstream POST. Exact duplicate IDs recover the original operation;
changed immutable input under that ID is rejected. Unknown acceptance keeps its
reservation. Do not issue a new request ID merely to retry a timeout: check the
original status and supplier records first.

The private SQLite state contains response text until its configured retention
expiry. An owned server task sweeps on startup, approximately once per second
while running, and on orderly shutdown; request/status operations sweep too.
SQLite uses `secure_delete` and closes its connections. A sweep failure stops
acceptance of new requests. Scheduling and database contention can delay a
sweep; SQLite permits a 10-second busy wait. This is not a guarantee of physical
storage erasure at an exact wall-clock instant, and offline snapshots/backups
need their own retention policy. Request/body hashes, usage counters and
tombstones remain to prevent replay. Retain this state across restarts. Removing
it resets local anti-replay and quota history; do not erase it to bypass a cap or
an uncertain operation. Local expiry does not erase supplier-retained data.

The upstream timeout is a total request deadline, including response-body reads.
The CLI defaults to a 660-second MCP read timeout, allowing the maximum
600-second upstream deadline plus transport overhead. Override the common
`--timeout-seconds` option (1–660) before the command only when appropriate;
an early client timeout still requires status recovery, never resubmission.

The MCP bearer represents a trusted service/operator. `workspace_id` scopes
operation lookup but is not an end-user identity verification mechanism. Keep
this port private; do not expose it as a public browser/API endpoint. For remote
operator use, tunnel the loopback port through your existing authenticated SSH
connection. Canonical user entitlement, external-transfer UI consent, payments,
supplier qualification and production deployment are separate integration work.
