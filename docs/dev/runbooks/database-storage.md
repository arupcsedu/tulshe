# Session-bound RDS storage verification

The optional `services.api.database_storage` verifier checks actual AWS metadata for the database session already used by readiness. An environment declaration alone cannot verify encryption. The default local/development configuration makes no SDK calls and reports storage verification as unavailable. The local LUKS/PostgreSQL drill is separate evidence and cannot activate this managed-storage gate.

Deployment configuration must explicitly provide:

```text
TULSHE_DATABASE_STORAGE_BACKEND=aws-rds
TULSHE_DATABASE_RDS_ARN=arn:<partition>:rds:<region>:<account>:db:<instance-name>
TULSHE_DATABASE_KMS_KEY_ARN=arn:<partition>:kms:<region>:<account>:key/<key-id>
```

Use the exact instance and customer-key ARNs, with matching partition, region and account. UUID and `mrk-` multi-region key identifiers are supported; aliases are rejected. The current database DSN must have one explicit direct RDS hostname, one explicit port, `sslmode=verify-full` and an approved mounted PEM CA file. The hostname must use the expected instance name and regional RDS domain, including the `.com.cn` suffix in China. Custom CNAMEs, RDS Proxy, hostaddr overrides, multihost DSNs, Aurora and cluster endpoints are outside this verifier's accepted profile. It never opens another connection to verify a different database.

The existing PostgreSQL security probe checks the configured CA, matching active libpq TLS parameters and the current backend's `pg_stat_ssl` record. Storage verification additionally requires exact parsed/active host and port equality and a stable backend PID. It then requests one instance by its full ARN using `DescribeDBInstances`. Exactly one unpaginated result must identify that ARN/name, report status `available`, engine `postgres`, `StorageEncrypted=true`, the pinned KMS ARN and the same live-session endpoint/port. Other instances, a local PostgreSQL connection or an encrypted database elsewhere cannot satisfy this binding. AWS documents those fields in [DescribeDBInstances](https://docs.aws.amazon.com/AmazonRDS/latest/APIReference/API_DescribeDBInstances.html) and [DBInstance](https://docs.aws.amazon.com/AmazonRDS/latest/APIReference/API_DBInstance.html).

The verifier calls `DescribeKey` using the full pinned ARN and requires the same account/ARN, customer management, enabled state, symmetric default key type and encryption/decryption usage. It does not infer a key's policy, grants, rotation, backup retention or disaster-recovery readiness from that response. See [DescribeKey](https://docs.aws.amazon.com/kms/latest/APIReference/API_DescribeKey.html) and [KeyMetadata](https://docs.aws.amazon.com/kms/latest/APIReference/API_KeyMetadata.html).

Both service clients reuse the managed keyring's hardened Botocore session before credential resolution: bounded connection/read timeouts and retries, HTTPS certificate validation, approved regional endpoints, no configured endpoint overrides or proxy settings, and only the permitted workload credential providers. Environment endpoint overrides are rejected before credential resolution; static/environment/shared-file credentials and generic assume-role chains are rejected. The deployment identity needs read access to the selected instance and customer-key metadata. No database/cloud resource creation, key generation, encryption operation, routing change or storage mutation is performed. The SDK must be installed in the selected deployment; a missing SDK or denied provider call fails closed.

Configuration and active-session bindings are checked again after provider responses. Failure, malformed metadata, identity mismatch or a changing session keeps `storage_encryption_verified=false` with a static sanitized status. Public status includes only booleans, fixed scope/status strings and a configuration digest; it omits ARNs, account identifiers, hosts, DSNs, passwords and provider diagnostics. Proof is a current provider/session observation rather than a durable signed attestation or a claim about every replica, snapshot or storage service.

Readiness uses this result for its existing production database-storage gate. Database TLS, managed application-object keys, moderation and the other readiness checks still apply independently. `production_qualified` remains false even when this narrow storage check passes; representative quality, fleet and broader deployment acceptance are separate work.

The standalone default is observation-free:

```sh
python -m services.api.database_storage
```

After configuring the intended deployment and its workload identity, an operator can explicitly probe:

```sh
python -m services.api.database_storage --probe
```

Missing backend/pins cause no SDK probe. The explicit probe uses the configured database session and returns sanitized status; it prints no connection string or provider response. Local environment flags remain unchanged by the command. CPU tests inject synthetic SDK clients and use the real libpq parser and synthetic CA/session fixtures:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  services/api/test_database_storage.py services/api/test_database_security.py \
  services/api/test_kms_keyring.py -p no:cacheprovider
```

Those tests establish implementation contracts only. Actual AWS identity, RDS/KMS metadata, current production TLS and operational recovery remain deployment verification until exercised against approved real resources.
