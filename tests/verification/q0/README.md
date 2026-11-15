# Independent verification: Q0

This packet owns verification code and sanitized evidence only. Production defects go to the implementation owner. Tests use the public API, never an implementation's private billing helpers.

## Reproduce

Start the CPU development profile and seed its disposable PostgreSQL database, then run:

```sh
TULSHE_API_URL=http://127.0.0.1:8000 .venv/bin/python -m pytest tests/verification/q0 -q
```

`test_reference.py` is D0 and needs no server. Public API tests are D1 only when the server uses real PostgreSQL; deterministic worker output does not establish real model quality. Use a fresh database for the complete suite. Tests deliberately consume the Free fixture wallet and therefore must not target a personal or production database. API tests require `TULSHE_API_URL` explicitly rather than guessing a remote destination.

For evidence tied to a candidate:

```sh
.venv/bin/python tests/verification/q0/run.py
```

The runner writes the Git candidate, runtime, command, exit code, JUnit result and raw sanitized test output to `artifacts/verification/q0/`. The report distinguishes tests run against dirty source from committed candidates.

## Acceptance and qualification

See [acceptance-matrix.md](acceptance-matrix.md). Missing native runners, GPU models, credentials and approved provider terms are BLOCKED, never passing checks. D0 reference-model checks establish the arithmetic expected by the API checks, not the integrity of the deployed ledger by themselves.
