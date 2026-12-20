# Disposable SQL verification for host engineering registration

The seven cases in `services/api/test_model_lab_host_engineering_owned.py` cover
the actual PostgreSQL role/head/import lookup, append/replay/conflict behavior,
immutable old receipt rows and the existing authenticated public projection.
Only the signed-host verifier return is replaced with an explicitly synthetic
boundary double; these are not genuine native measurements or approvals. The
separate CPU suite authenticates synthetic signed host/child/artifact proofs.

Do not start this fixture while a native operation or ModelLab worker is active.
Unrelated container creation can affect controller custody observations. Wait
for both native video requests and original worker cleanup/drain to finish.
This test addition was prepared with syntax checking only; its SQL cases must
be executed separately before accepting the registration integration.

From the checkout containing these commits, use the existing private operator
wrapper after the custody window is clear. The following command is prepared
for this deployment; the output directory must not already exist:

```bash
/raid/arup/tulshe/.venv/bin/python -B \
  /raid/arup/tulshe/.data/worktrees/ltx-campaign-api-20261219/.data/run-campaign-owned.py \
  host-engineering-owned-20261220-v1 \
  services/api/test_model_lab_host_engineering_owned.py
```

The wrapper invokes the tracked `tests/verification/owned_postgres.py` helper
with one fresh nonce, loopback random port, `cpu_qa` user/database and an exact
container/volume/network custody receipt. The test's autouse boundary rejects
missing database configuration, non-loopback hosts and standard/application
ports. It creates a fresh schema, temporary synthetic keyring and metadata-only
fixture files. No actual host profile, deployment signing key, media archive,
model, external provider, GPU or production database is used.

Keep `.data/host-engineering-owned-20261220-v1/pytest.log`, `verification.json`
and the nested `postgres` custody receipt. Require seven passed, zero skipped
and successful exact-nonce container/volume/network removal before proceeding.
If a Docker acknowledgement is uncertain, inspect only the recorded nonce and
resource IDs; do not create a retry fixture, prune resources or restart Docker.
Never redirect these tests to the application database. This SQL test grants no
scientific admission, funding, quality, cost or release qualification.
