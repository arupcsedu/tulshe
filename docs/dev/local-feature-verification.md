# Local feature verification

Run from the project checkout with its existing virtualenv, pinned Node,
Playwright browser/dependencies and Docker access. PostgreSQL's pinned image
must already exist locally; the runner uses `--pull never`.

```sh
.venv/bin/python tools/verify_feature.py registered-json
.venv/bin/python tools/verify_feature.py research-sections
TULSHE_WORKSPACE_DOCUMENTS_DECODE_RUNTIME_FILE=/absolute/private/reviewed-decoder-pin.json \
  .venv/bin/python tools/verify_feature.py workspace-documents
TULSHE_UNICODE_PDF_EXECUTION_RELEASE=1 \
  .venv/bin/python -B -m tests.verification.unicode_pdf.runner
```

Each command creates one fresh nonce-labeled PostgreSQL container, volume and
network and publishes only an ephemeral loopback port. It passes a private
custody receipt and DSN to the reviewed independent API and browser campaigns.
Those campaigns use fresh schemas, encrypted data roots and credentials, verify
the live database identity before imports/migrations, and reject port 55432.
The context removes only its own exact labeled Docker resources after child
cleanup. Raw results remain private under `.data/<feature>/`; sanitized accepted
evidence is published separately under `artifacts/verification/`.

The registered JSON campaign uses synthetic tokenizer/completion bytes through
real API/worker transport paths. Research sections use an original frozen
synthetic corpus through the actual research and document encoders. Neither
command starts a native model, changes a runtime attestation, or uses a GPU.
Native verification must separately use the exact qualified model/runtime on
physical devices 0 and 4 under the two-A100 admission policy.

Operator format definitions use the private regular-file registry described in
[ADR 0013](decisions/0013-approved-json-formats.md). Installation alone does not
advertise a custom format on an unqualified native schema/parser profile.
Research section semantics are specified in
[ADR 0014](decisions/0014-research-evidence-sections.md).

Workspace documents require the existing reviewed offline decoder pin and cached
image for genuine uploads. Only that small source/image metadata file is copied
into each run; the main data directory is not linked. The campaign checks source
hashes, image identity, CPU/no-network/no-GPU execution and exact decoder cleanup.
It independently verifies original byte ranges, encrypted storage, source
withdrawal, report/export revocation and unchanged financial receipts. See
[ADR 0015](decisions/0015-workspace-document-research.md).

The Unicode PDF component command requires the declared pinned shaping
dependency and cached Chromium/Poppler tools. It creates its own private RAM
scratch, renders original Bengali/Latin vectors, checks logical text and fonts,
and compares actual PDF rasters with independently shaped Chromium references.
Deliberately unshaped and blank controls must fail the same comparator. Run the
workspace-documents campaign on the same source for actual web upload, research
and priced PDF-download integration. Component and integration receipts remain
separate. See [ADR 0016](decisions/0016-bengali-latin-research-pdf.md).
