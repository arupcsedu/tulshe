# AWS KMS wrapped application keys

The optional `services.api.kms_keyring` backend keeps only KMS ciphertext data
keys in its mounted JSON file. Existing chunked AES-GCM object/record formats
and context binding remain compatible. Plaintext data keys are returned by KMS
into process memory for encryption; this Python implementation cannot promise
memory zeroization. It never writes plaintext key material to the keyring.

The default backend remains `local`. A deployment may explicitly select:

```text
TULSHE_CRYPTO_BACKEND=aws-kms
TULSHE_CRYPTO_KEYRING_FILE=/private/mounted/wrapped-keyring.json
TULSHE_KMS_REGION=APPROVED_REGION
TULSHE_KMS_KEY_ARN=FULL_CUSTOMER_MANAGED_KEY_ARN
TULSHE_KMS_ENVIRONMENT=APPROVED_NONSECRET_ENVIRONMENT
```

The ARN must identify an immutable key, rather than an alias, with the exact
configured region/account. `DescribeKey` must report an enabled customer-managed
`SYMMETRIC_DEFAULT` key with `ENCRYPT_DECRYPT` usage. Each wrapped key uses the
exact nonsecret encryption context `{app:tulshe,environment:...,key_id:...}`.
Never put prompts, tenant names, emails or private content in this context:
AWS can record it in CloudTrail.

The SDK resolves credentials without explicit access keys. Only IAM instance
roles, container roles and web-identity roles are accepted. Generic assumed-role
results are rejected because their source might be static credentials. An
explicit three-provider resolver is installed **before any provider loads**;
static environment/shared-file, process, SSO and generic assumed-role providers
are absent, so a rejected credential process cannot execute first. A final
resolved-method check remains as defense in depth. Deployment
owners must separately approve workload-identity trust policies. Any
`AWS_ENDPOINT_URL` or `AWS_ENDPOINT_URL_*` environment setting is rejected before
credential resolution. Core-session endpoint overrides are disabled and default
client timeout/retry/proxy/region and TLS-verification settings are installed
before credential resolution, so internal web-identity STS clients inherit them.
Shared-file service endpoints and configured proxies are ignored. Normal AWS
STS/KMS HTTPS endpoints use certificate verification, two total request attempts,
two-second connect and three-second read timeouts. There are at most32 retained
keys per bounded metadata file. Each read describes the KMS key and decrypts
the retained data keys; callers should budget for that bounded provider work.
Access failures, disabled/wrong keys, malformed ciphertext and configuration
errors fail closed without falling back to a local keyring.

Instance metadata is pinned to IPv4 `http://169.254.169.254/`, requires IMDSv2
(no IMDSv1 fallback), and uses a two-second timeout with one attempt. Custom
`AWS_EC2_METADATA_SERVICE_ENDPOINT` settings are rejected; shared SDK endpoint,
mode and version overrides cannot change those fixed fetcher settings. The
metadata fetcher HTTP sessions use verified TLS where applicable and empty
proxy maps, even when ambient HTTP/HTTPS/ALL_PROXY variables are set. The global
process environment is left intact for unrelated clients.

Container credentials admit only `/v2/credentials/{bounded-id}` relative URIs,
the matching ECS `http://169.254.170.2/v2/credentials/{bounded-id}` full URI,
or EKS `http://169.254.170.23/v1/credentials`. Simultaneous relative/full URIs,
other paths/hosts/schemes/query parameters and arbitrary HTTPS endpoints fail
before token loading. Container HTTP has a two-second timeout and one attempt,
with no proxy forwarding. Standard projected token-file symlinks remain
supported by the SDK; token values/references are never written to evidence.
The normal link-local metadata protocols are HTTP, not managed TLS proof.

Provisioning and rotation are explicit external operations. They use
`GenerateDataKey`, cost/account policy must be approved, and this project has
not executed them against an AWS account. The output parent must already be
private0700 and each output must be a new filename. Metadata is exclusive-create
0600, owned, regular, bounded and cannot be a link. Rotation authenticates and
retains old wrapped keys in the new file; it never edits the previous file.

```sh
.venv/bin/python -m services.api.kms_keyring provision \
  --output /PRIVATE/wrapped-v1.json --region APPROVED_REGION \
  --key-arn FULL_CUSTOMER_MANAGED_KEY_ARN --environment APPROVED_ENVIRONMENT

.venv/bin/python -m services.api.kms_keyring rotate \
  --previous /PRIVATE/wrapped-v1.json --output /PRIVATE/wrapped-v2.json \
  --region APPROVED_REGION --key-arn FULL_CUSTOMER_MANAGED_KEY_ARN \
  --environment APPROVED_ENVIRONMENT
```

No retirement, local-key import, automatic migration or deployment switch is
provided here. Do not replace an existing local keyring with a fresh KMS file:
old envelopes require their original data keys. Preserve approved old-key
custody and use a separately reviewed re-encryption/migration procedure.
This backend concerns application keys, not PostgreSQL/PVC/collector encryption,
native registry keys, regional failover or model authority.

Tests inject a fake SDK and exercise actual local envelope encryption plus
identity/context/policy failures. They establish implementation behavior only;
they do not prove an actual role, key policy, CloudTrail coverage, key revocation,
external access, managed KMS qualification or production eligibility.

Primary AWS references: [GenerateDataKey](https://docs.aws.amazon.com/kms/latest/APIReference/API_GenerateDataKey.html),
[Decrypt](https://docs.aws.amazon.com/boto3/latest/reference/services/kms/client/decrypt.html),
[DescribeKey](https://docs.aws.amazon.com/boto3/latest/reference/services/kms/client/describe_key.html),
[credential providers](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)
and [retry configuration](https://docs.aws.amazon.com/boto3/latest/guide/retries.html).
The [AWS endpoint rules](https://docs.aws.amazon.com/sdkref/latest/guide/feature-ss-endpoints.html)
and official [botocore session source](https://github.com/boto/botocore/blob/develop/botocore/session.py)
describe session configuration and default-client merging. Offline tests also
construct an unsigned STS client with the installed SDK and inspect inherited
settings without sending a request or resolving credentials.
AWS documents the standard [ECS credential path](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/security-iam-roles.html),
[EKS Pod Identity endpoint](https://docs.aws.amazon.com/eks/latest/userguide/pod-id-how-it-works.html)
and [IMDS controls](https://docs.aws.amazon.com/sdkref/latest/guide/feature-imds-credentials.html).
