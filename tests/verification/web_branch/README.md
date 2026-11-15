# Isolated web input drafts

This explicitly synthetic CPU fixture runs the real API and PostgreSQL migrations in a new disposable schema. It never restarts the ordinary API or enables native models. Private keys, encrypted data and actors remain under the ignored fixture root.

Start from the project root:

```sh
.venv/bin/python tests/verification/web_branch/fixture.py --root .data/web-branch-fixture
```

The root must be empty. API8023 is exclusively owned by this fixture. In another terminal, from `apps/web`, start the owned Vite5174 with `VITE_API_URL=http://localhost:8023 npm run dev -- --port 5174 --strictPort`, then run `TULSHE_WEB_BRANCH=1 TULSHE_BROWSER=chromium npm exec -- playwright test -c playwright.branch.config.ts`. Firefox and WebKit use the same tests and the documented private codec environment. Output directories must differ per engine/run to preserve failures.

The four cases cover explicit source restoration, no automatic quote/admission, same-project immutable child lineage, original-input immutability, research mode changes, media detachment, viewer/foreign denial, and missing-model recovery. The retired-model case injects only the draft metadata response; successful child lineage cases use the real endpoint and ledger.

Terminate only the fixture's recorded PID with SIGTERM after testing. Its `finally` stops its own worker, records aggregate counts and drops only its random `web_branch_*` schema. Stop the separately owned Vite process too. A new run uses a new empty root; retain prior private receipts.
