Read-only deployed ModelLab dashboard verification
=================================================

`tools/verify_model_lab_dashboard.mjs` observes an existing application through
Chromium and the real HTTP API. It uses an existing local development-session
profile; it never creates a session, admits work, changes application records,
starts a model, calls a provider or reads protected artifact/media bytes.

The application, web dependencies and Playwright Chromium must already be
installed and running. The credential profile must be an absolute, owned,
mode0600 regular file with one link and no symlink ancestors. Its existing JSON
fields are `token`, `csrf_token`, `user`, and `workspaces`. The requested workspace
must occur in that profile and in the actual authenticated `/v1/me` response.
The tool does not print credentials, headers, HTTP bodies, browser console
messages or exception stacks. Do not supply token values on the command line.

From the project root after installing this tool:

```bash
.tools/node-v22.23.5-linux-x64/bin/node tools/verify_model_lab_dashboard.mjs \
  --session-profile /raid/arup/tulshe/.data/ltx-campaign-completion-20261219/live-private-session-v3.json \
  --workspace workspace_alpha \
  --experiment lab_9e8ddbfe0a7c4c699ad301dbb8aad82c \
  --web-url http://127.0.0.1:5173 \
  --output /raid/arup/tulshe/.data/ltx-native-followup-20261220/readonly-dashboard-new-run \
  --screenshot
```

Choose an unused output directory name for each observation. Its existing
parent must be owned and mode0700. The tool creates the leaf directory0700 and
its files0600, exclusively, and refuses to overwrite any prior evidence. No
credential/profile file is copied into it. `verification.json` is sanitized;
the optional `dashboard.png` remains a private screenshot of the account UI.

On another machine, use its local Node executable, installed web dependencies,
existing session-profile path, workspace/experiment IDs and loopback URL. In an
isolated checkout without its own `apps/web/node_modules`, add
`--playwright-package /absolute/path/to/installed/apps/web/package.json`. This
selects the already installed Playwright package, not a new application server.

The observer enforces these boundaries:

* All page HTTP requests must be GET or HEAD at the exact supplied loopback
  origin. Attempted writes or foreign-origin requests fail the verification
  before they reach the network. Service workers and downloads are disabled.
  Genuine responses are relayed unchanged with redirects disabled at transport;
  a redirect response fails before a second hop. No HTTP fixture or replacement
  response body is generated.
* Protected asset, artifact, review-packet, download and media requests are
  cancelled before network access. Such cancellation is recorded separately;
  no placeholder HTTP response is injected. Local WebSockets, including Vite
  HMR, are closed without connecting; foreign WebSockets fail verification.
* It navigates only to Model lab, selects the specified existing experiment,
  loads bounded history pages if necessary, and expands the recorded engineering
  details. It does not click creation, review, cancel, resume or release controls.
* The phase API summary must match every rendered status, wall-time cell and
  scope. Unrecorded timing must show its empty-state message. Missing,
  unavailable or pending wall time is never replaced by zero. The quality,
  budget, GPU-busy-time and operating-cost exclusions remain explicit.
* Both fixed original and resource-corrected v4 report SHA identities must exist
  in the engineering API with negative qualification flags. Every ordered
  diagnostic method/status/blocker row must match the displayed UI. The UI
  currently shows identical method IDs for these two runs, so the proof does
  **not** claim the distinct report hashes themselves are displayed.
* The API phase/diagnostic facts are fetched again after the UI comparison. A
  changed observation fails rather than combining two different states.

The default observation deadline is90 seconds, configurable from15 to180 with
`--timeout-seconds`. History is at most8 pages by default, configurable from1
to20 with `--max-feed-pages`; it never submits a new experiment to obtain a
selectable result. JSON response reads are limited to4MiB and the optional PNG
to20MiB. Browser/context shutdown runs in `finally`; bounded fallback signals
apply only to the exact browser child created by this invocation.

Exit0 means the real endpoint contracts and visible panel agree. It establishes
neither authentic external identity, model quality, scientific completion,
release approval nor a self-attested application Git build identity. A local
verifier source hash is recorded separately. Live verification of a timing
state still requires an existing original record of that state; the tool does
not manufacture measured/unavailable records for testing.

Pure controls, without HTTP, sessions, browsers or an application database:

```bash
.tools/node-v22.23.5-linux-x64/bin/node --test tools/test_verify_model_lab_dashboard.mjs
```

These tests cover finite CLI bounds, loopback/request policy, credential and
create-only output files, timing state/rounding semantics, both negative camera
IDs and owned browser cleanup. Their small JSON examples are labelled unit
fixtures and are never registered as model or human evidence.
