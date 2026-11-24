This is an explicitly released CPU serving verification, not a synthetic text
result fixture. It reuses only the approved original CC0 SmolLM2 experiment.

The harness requires a separately owned PostgreSQL DSN in
`TULSHE_VERIFY_DATABASE_URL`, a committed reviewed checkout, cached dependencies,
the cached pinned CPU image/model, and
`TULSHE_CPU_HTTP_MODEL_EXECUTION_RELEASE=1`. It never starts PostgreSQL, chooses
the main database, downloads dependencies/models, or starts a GPU runtime.

After the root coordinator releases execution:

```sh
.venv/bin/python tests/verification/cpu_http_model/browser.py run
```

Do not run the old private-adapter browser harness for this packet: it uses fixed
ports and an existing public source registry. This harness uses fresh registries,
keys and a disposable schema. The caller owns PostgreSQL container/volume/network
disposal after the harness has sealed its schema/process/cell cleanup receipt.

The campaign performs one independent held-out base/adapter evaluation, one real
Staff verification generation (at most12 tokens), and one ordinary web job (at
most6 tokens,20 engineering credits). Its13 browser milestones check signed5/7
source bundles, original signed legacy3/6 reads, namespace denial, actual CPU text,
one intent/settlement, encrypted receipts and purge, reload without generation,
and removal of only the new private cell after its owned grant is withdrawn.

Evaluation forwards and the model warm forward are recorded separately from
generation. Their count provenance is the exact executed source loop and signed
result, not an independent model-hook counter. No representative response
quality, private-corpus training, production eligibility, GPU or fleet claim is
made. Legacy releases acquire no new HTTP-bounds claim and are never launched.

Private raw Playwright/API logs, checkpoints and diagnostics go beneath
`.data/cpu-http-model/`. Failure receipts retain their original cleanup results.
The harness does not modify the Git index or publish evidence.

`support.py` provides import-safe explicit-DSN, Node resolution, process/port,
hash and source-snapshot helpers for later isolated account/editor campaigns.
