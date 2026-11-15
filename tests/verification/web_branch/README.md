# Isolated web input drafts

This explicitly synthetic CPU fixture runs the real API and PostgreSQL migrations in a new disposable schema. It never restarts the ordinary API or enables native models. Private keys, encrypted data and actors remain under the ignored fixture root.

Start from the project root:

```sh
.venv/bin/python tests/verification/web_branch/fixture.py --root .data/web-branch-fixture
```

The root must be empty. API8023 is exclusively owned by this fixture. In another terminal, from `apps/web`, start the owned Vite5174 with `VITE_API_URL=http://localhost:8023 npm run dev -- --port 5174 --strictPort`, then run `TULSHE_WEB_BRANCH=1 TULSHE_BROWSER=chromium npm exec -- playwright test -c playwright.branch.config.ts`. Firefox and WebKit use the same tests and the documented private codec environment. Output directories must differ per engine/run to preserve failures.

The four cases cover explicit source restoration, no automatic quote/admission, same-project immutable child lineage, original-input immutability, research mode changes, media detachment, viewer/foreign denial, and missing-model recovery. The retired-model case injects only the draft metadata response; successful child lineage cases use the real endpoint and ledger.

Terminate only the fixture's recorded PID with SIGTERM after testing. Its `finally` stops its own worker, records aggregate counts and drops only its random `web_branch_*` schema. Stop the separately owned Vite process too. A new run uses a new empty root; retain prior private receipts.

## Canonical provider protocol fixture

After the branch fixture stops, a new empty root with `--providers` enables only
two test-operator profiles from the backend owner's fixtures. Use
`.data/web-provider-fixture` as that new root. Native/live-model engines remain
disabled. The fixture injects `MockTransport` into every provider request/output
fetch; global sync/async TCP HTTP transport constructors fail closed. Unix
transports remain available only for the strict codec broker. This includes
blocking a cleanup fallback from accidentally reaching a supplier.

Run `TULSHE_WEB_PROVIDER_PROTOCOL=1 npm exec -- playwright test -c playwright.providers.config.ts`.
The two cases cover explicit provider handling consent, one canonical MCP job
each, full strict-decoded media playback, checksum-verified download, paid-only
settlement and ordinary wallet history. Sources are offline generated blue MP4
and constant PCM WAV fixtures; no provider model/rate/invoice is qualified.
`test_network_guard.py` checks the TCP-denial boundary in its own child process
without contaminating the regular test runner.

Run provider engine processes sequentially: their exact before/after wallet
assertions intentionally share the fixture owner. Parallel browser processes
can both settle valid jobs inside the same balance observation window. The
initial parallel Firefox/WebKit reports retain that harness failure; serial
reruns keep the exact settlement assertions intact.
