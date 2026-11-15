# Isolated moderation browser fixture

`tests/verification/web_safety/fixture.py` runs the real API and CPU fixture
worker on loopback8022, with a fresh PostgreSQL schema, encrypted data, signing
keys, cache store and lineage root. It changes no shared worker configuration or
default SQL schema. Its scanner is a fixed synthetic protocol oracle: inputs
allow; outputs and valid uploads require review. This tests quarantine, appeal
and release mechanics; moderation quality remains unqualified.

Start with a new empty private root:

```sh
.venv/bin/python tests/verification/web_safety/fixture.py --root .data/web-safety-new-run --port 8022
```

The default disposable-schema host is local PostgreSQL55432;
`TULSHE_VERIFY_DATABASE_URL` can select a separate verification database. No
native models are enabled. Image validation uses the existing private decode
broker without changing its configuration. Run a separate frontend on5174 with
`VITE_API_URL=http://localhost:8022`; the fixture CORS origin is
`http://localhost:5174`. Actor IDs are in the private `actors.json` receipt.

The independent driver is
`tests/verification/web_safety_browser/browser.mjs`. The test-only
`GET /__fixture__/status` exposes per-job execution counts and buffered/published
text hashes, without raw text. Compare each successful job's hashes before and
after staff allow and require exactly one generation. Test reviewed upload bytes
are denied until release, then verify the original content hash and preview.
Malformed PNGs must fail decode before invoking the scanner.

`POST /__fixture__/shutdown`, SIGTERM or SIGINT stops only this API/worker and
drops its exact disposable schema. Private final counters and a stopped receipt
remain for evidence. A root with any existing receipt is refused before SQL
connection; use a fresh empty root for another run. If the process is killed
without cleanup, its private `active.json` identifies the one fixture schema for
explicit cleanup. Never run this synthetic scanner in the ordinary application.

Local browser evidence passed all nine cases: three each on Chromium, Firefox
and WebKit. See
`artifacts/verification/web-backend/safety-web.json` and
`artifacts/verification/web-safety-fixture/summary.json`. Six completed fixture
jobs each generated once; one earlier held harness attempt was removed with the
schema. The fixture API stopped and no `web_safety_*` schemas remained. Initial
browser harness failures are retained separately in the independent evidence.
