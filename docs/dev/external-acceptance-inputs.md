# Inputs for the remaining external acceptance

The December4 [completion report](remaining-features-20261204.md) separates local
engineering tests from these remaining acceptances. The user will arrange
reviewers and provision the integration resources. Supply approved profile names
or private configuration/secret-store locations, not secret values in chat.

| Acceptance | Needed input |
| --- | --- |
| Independent quality/accessibility | Real reviewer identities/public signing keys, exact competence/locales, approved case/rubric policy and actual independent observations. Bengali/audio/lyrics, research, image/video and human screen-reader sessions have separate requirements. Supply permission-cleared speaking material and timing observations for lip-sync. |
| Broader training/private models | Rights/consent/retention-approved training and held-out manifests, supported exact model/profile, evaluation criteria and execution budget. Current original-CC0 four-update fixtures cannot qualify arbitrary private corpora. |
| Authentic payment | Registered Stripe test account/products/prices, approved ingress/webhook origin, scoped mounted `STRIPE_TEST_SECRET_FILE` and `STRIPE_WEBHOOK_SECRET_FILE`, and an eligible test workspace/user. Start with the bounded unqualified canary below. |
| Authentic generation provider | An approved profile/credential location for a supported supplier, exact model/region/egress/retention policy, callback/polling setup and bounded spend. See [provider profiles](runbooks/provider-profiles.md). Keep original unknown operations for reconciliation. |
| External identity | Approved OIDC issuer/client profile, registered redirect/logout origins, trusted public TLS and required assurance/MFA policy. The earlier private-CA Keycloak checks do not qualify an external issuer/browser. |
| Qualified moderation | Actual qualified scanner endpoint/service credential, immutable scanner/policy release and required retention/decision rules. Required-mode synthetic scanner checks cannot supply this authority. |
| Managed secrets/storage | Approved workload role and customer-managed KMS keys, exact managed-keyring scope, direct encrypted PostgreSQL RDS instance, CA/verify-full DSN and backup/recovery resources. See [KMS](../../services/api/KMS_KEYRING.md) and [database storage](runbooks/database-storage.md). The [copy-migration primitive](../../services/api/KEY_MIGRATION.md) passed local AES/injected-KMS checks; a separate local staff-web cutover and cross-epoch rollback now passed, as recorded in the [local follow-up](local-completion-20261205.md). Authentic managed-key execution, complete store/context inventories and deployment-qualified cutover/retirement remain required. |
| Research QA retention | **Completed December 10.** The locally established process-visible context passed freeze/dry-run and removed the retired raw campaign before expiry. The capture root is absent; sanitized evidence, runtime, ledger and receipts remain preserved. No administrator input or timer remains necessary for this closed campaign. See [actual cleanup evidence](../../artifacts/verification/local-completion-20261210/research-retention.json). New source campaigns still require their own approved retention policy and cleanup. |
| Actual economics/fleet | Genuine covered-period invoices/contracts/utility records, finance-owner allocation policy, node/idle/failure/PUE accounting, and separate approved fleet/overflow capacity and failure windows. Two GPUs cannot establish 80-/152-GPU acceptance. |

## First authentic payment canary

Use a private `TULSHE_PAYMENT_CANARY_POLICY_FILE` and exact
`TULSHE_PAYMENT_CANARY_DEPLOYMENT_ID`. The closed policy shape is defined by
`CANARY_FIELDS` and its validator in [commerce.py](../../services/api/commerce.py).
It binds the actual database namespace, data root, origin, workspace/users,
Stripe account, registered one-time pack/amount, short approval deadline and
finite nominal test call/spend caps. It requires a real reviewable scope; do not
fabricate deployment/account identity or set `sandbox_qualified=true` merely to
unlock the first test.

The existing qualified-channel policy remains a different lane. The first
unqualified canary permits no subscriptions, billing portal or production money.
An original pre-POST intent survives disconnect/crash/expiry. Unknown acceptance
never authorizes a second POST; a session without an acknowledged identity waits
for a verified callback. Preserve the original intent, profile and callbacks
until canonical reconciliation completes.

## Finance evidence

The deliberately invoked [invoice-ingest boundary](../../tools/PROVIDER_INVOICE_INGEST.md)
requires a real existing supplier ledger, exact original source document hash,
reviewed proof/line/key hashes, finite operation scope and an approved private
profile. Keep the finance HMAC key outside generation/API runtime. A signed
internal line alone does not establish authentic vendor origin or actual cost.

## Human review handoff

Private Bengali and music draft materials are already prepared at the locations
in the completion report. Review and approve the rubric/case scope before
freezing a packet with [quality_review.py](../../ml/quality_review.py). Register
real reviewer authority and exact locale competence; the tooling never aliases
`bn`, `bn-BD` and `bn-IN` automatically. Collect actual signed observations rather
than populating scores or human-participation flags from an agent.

The user supplied licensed LTX2.5 access and a local credential/weight location
on December 11, superseding the earlier unavailable-access answer. The six exact
components at revision `49b093a39c19169a8a81721dcc541e07e945232f` have been hashed.
License acceptance/commercial authority is the user's explicit attestation;
credentials and weights remain private. See the [local LTX setup procedure](ltx25-local-setup.md)
for the supported audio-driven profile and separate native/browser verification
requirements. Independent perceptual quality and lip-sync acceptance still need
real reviewers; access approval alone supplies neither result.
