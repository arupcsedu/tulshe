# Independent verification: Q0

This packet owns verification code and sanitized evidence only. Production defects go to the implementation owner. Tests use the public API, never an implementation's private billing helpers.

## Reproduce

Start the CPU development profile and seed its disposable PostgreSQL database, then run:

```sh
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
TULSHE_TEMPORAL_ADDRESS=127.0.0.1:7233 \
TULSHE_S3_API_URL=http://127.0.0.1:8001 \
.venv/bin/python tests/verification/q0/run.py
```

Reference, research, text adapter, provider simulator and training tests are D0 and need no running server. API and worker tests are D1 only when backed by real PostgreSQL. Tests inject unique synthetic users/workspaces/lots with independent SQL, then exercise the public API. They can repeat without resetting shared state. The suite must target the disposable CPU-dev environment: it can run the fixture dispatcher, create financial test postings, delete its own accounts and expire its own worker lease. Deterministic output does not establish real model quality.

The Temporal lane requires a running interactive Temporal worker. The S3 lane requires an API with `TULSHE_STORAGE_BACKEND=s3` and a real local S3-compatible service. Missing environment variables explicitly skip those lanes. Other API tests use `TULSHE_API_URL`; all financial fixture setup requires the explicit database variable. Full instructions are in `docs/dev/README.md`.

For evidence tied to a candidate:

```sh
# Export the environment variables above, then:
.venv/bin/python tests/verification/q0/run.py
```

The runner writes the Git candidate, runtime, command, exit code, JUnit result and raw sanitized test output to `artifacts/verification/q0/`. The report distinguishes tests run against dirty source from committed candidates.

## Acceptance and qualification

See [acceptance-matrix.md](acceptance-matrix.md). Missing native runners, GPU models, credentials and approved provider terms are BLOCKED, never passing checks. D0 reference-model checks establish the arithmetic expected by the API checks, not the integrity of the deployed ledger by themselves.
