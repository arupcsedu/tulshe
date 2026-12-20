# GitHub release delivery

The transport is implemented and tested with local synthetic evidence and mocked
HTTP. No GitHub credential was read, no external request was sent, and no release
was created during development. Actual GitHub interoperability remains an
operator exercise after the scientific, human, rights and credential gates pass.

`services.api.model_lab_campaign_delivery.publish` is the local coordinator entry
point. It takes a current canonical campaign row and stable references only:

```python
request = {
    "final_evaluation": {"evidence_id": "...", "digest": "..."},
    "rights_reference": {"evidence_id": "...", "digest": "..."},
    "review_ids": ["...", "...", "..."],
    "critical_safety_reference": {"evidence_id": "...", "digest": "..."},
}
```

The server replays the original final evaluation, current campaign head,
issuer-backed noncommercial redistribution rights, eligible release reviewers,
and actual scientific training receipt. Missing gates or a missing approved
profile produce zero HTTP requests. Browser paths, candidate hashes, approval
flags, upload URLs and arbitrary asset lists are rejected.

The server constructs exactly five assets: `adapter_model.safetensors`,
`adapter_config.json`, `MODEL_CARD.md`, `evaluation.json`, and `LICENSE.txt`.
Configuration permits only the existing typed training recipe. Evaluation exports
aggregate results without reviewer identities, private paths or scene records.
The signed legal approval's `document_sha256` must identify a protected proof:

```json
{
  "schema_version": "ltx-release-license-document-v1",
  "base_revision": "PINNED_LTX_2_5_REVISION",
  "scope": "noncommercial_adapter_redistribution",
  "license_text": "Exact approved public license text...",
  "redistribution_notice": "Exact approved public redistribution notice..."
}
```

No base model weights, dataset media or local credential files enter the bundle.
The adapter hash must equal the canonical validation-selected candidate. This
transport does not grant commercial distribution rights.

An operator must provision a new private credential profile and receipt key pair
for this transport. Existing Git/CLI credentials are never discovered. Set
`TULSHE_MODEL_LAB_GITHUB_RELEASE_PROFILE` to its canonical absolute path and
`TULSHE_MODEL_LAB_GITHUB_RELEASE_PROFILE_SHA256` to its externally approved exact
file SHA256. All profile, token and key files must be owned by the application
user, regular files with one link and mode0600. The operation root is mode0700;
the public key file contains32 raw Ed25519 public bytes. The private key is an
unencrypted PEM guarded by those filesystem permissions. Never commit them.

The exact profile schema is:

```json
{
  "schema_version": "ltx-github-release-v1-profile",
  "repository": "arupcsedu/tulshe",
  "target_commit_sha": "40_LOWERCASE_HEX_CHARACTERS",
  "publication_mode": "draft",
  "operation_root": "/operator/private/releases",
  "token_file": "/operator/private/github-token",
  "signing_private_key_file": "/operator/private/receipt-private.pem",
  "signing_public_key_file": "/operator/private/receipt-public.raw",
  "public_key_sha256": "64_LOWERCASE_HEX_CHARACTERS",
  "source_digest": "CURRENT_GITHUB_RELEASE_SOURCE_DIGEST",
  "max_asset_bytes": 629145600,
  "max_total_bytes": 671088640,
  "max_requests": 32,
  "timeout_seconds": 30
}
```

`github_release.source_digest()` pins the transport, bridge, canonical scientific
validators, revision authority and native receipt verifier. A source change
needs a newly reviewed profile SHA; it never silently
continues an earlier submission. The target repository is a code allowlist.
`publication_mode` is trusted server policy, not a request field. `draft` is the
conservative setup choice. A profile approved for `publish` still requires all
canonical gates. Actual token permissions must allow the approved repository's
release endpoints; account subscriptions are not used as API credentials.

The operator/coordinator supplies an authority-renewing `guard` callback and
canonical DB access to `publish`; the function rechecks canonical authorization
before each HTTP request. This local function is not a public file-upload route.
Use `observe_only=True` for GET-only observation of the same original submission.
Do not reuse a source/profile revision to replay a failed mutation.

The implementation creates a draft, uploads all five assets, downloads and
hashes the actual bytes, and publishes only under approved `publish` policy.
GitHub metadata calls use exact HTTPS `api.github.com` paths. Binary uploads use
only POST to the exact approved `uploads.github.com/repos/arupcsedu/tulshe/releases/ID/assets`
path; returned arbitrary `upload_url` values are ignored. An authenticated asset
GET may return200 or one302 to exact HTTPS `release-assets.githubusercontent.com`.
The redirected request is built fresh with no Authorization, cookies or client
auth. A second redirect, another hostname, userinfo, port or fragment fails
closed. Signed redirect query strings are hashed but never journaled in clear.
These endpoints follow GitHub's [release assets API](https://docs.github.com/en/rest/releases/assets)
and [documented release-download domain](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).

Sizes, response wall time and lifetime HTTP requests are capped. Reconciliation
counts the original and all observations toward the same request ceiling. A
private per-manifest mutex serializes network observation and submission. Every
original request gets an exclusive fsynced intent before sending; timeouts and
lost acknowledgements retain the original namespace. No POST or PATCH is retried.
Reconciliation can authenticate an already completed delivery; it cannot finish
an incomplete upload or turn a draft into a public release. An incomplete or
ambiguous original remains status-only for operator investigation.

Only after actual remote byte/hash checks does the host sign the delivery receipt.
`release_delivery` registration uses `model_lab_campaign_delivery.validate`, which
replays current canonical authorization and verifies the original receipt under
the approved profile's public key. It accepts no caller-selected receipt path.
A draft receipt cannot register as actual publication. The final
`release_publication` gate additionally requires `published=True` and
`all_remote_bytes_verified=True`.

Apply the additive API migration `059_campaign_release_delivery.sql` before
registering a delivery. It extends the scientific-record constraint while
preserving every kind admitted by migration057. A `release_delivery` does not
create an intermediate curriculum receipt or close a dataset stage. Only the
separately validated `release_publication` projects the final release into the
curriculum. The owned PostgreSQL controls exercise signed registration and its
exact replay, rejection of an unconfirmed transport receipt, all preserved
scientific kinds, and the absence of an intermediate curriculum closure.

Run the CPU controls without external requests:

```bash
python -B -m pytest -q services/model_lab/test_github_release.py services/api/test_model_lab_campaign_delivery.py
```

Run `services/api/test_model_lab_campaign_delivery_owned.py` only through the
existing disposable `tests/verification/owned_postgres.py` custody wrapper with
its private DSN supplied to the test child. It must never target the application
database. Those controls use local synthetic authority and mocked HTTP; they do
not constitute an actual release or scientific approval.

Scientific metric qualification, independent human decisions, authentic final
safety and operating costs, licensed redistribution approval, approved GitHub
credentials, and actual external acceptance are separate prerequisites. Passing
mocked transport tests satisfies none of those dependencies.
