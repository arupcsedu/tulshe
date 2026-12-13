# Chat workspace — December 12, 2026

The web composer is now a conversation. **New chat** creates a durable chat ID
and separate project. User messages and their ordinary generation jobs appear
in the conversation; new replies stay there. Enter sends; Shift+Enter inserts
a newline. Completed agent activity is expandable below each response; active
work remains visible. The composer follows the messages without covering them.
Text, Research, Music, Images and Videos retain their task/model controls.
Video proposals still require explicit approval before rendering.

**History** replaces the primary Jobs menu. Its submenu shows up to seven
recent conversations, ordered by last explicit use. Clicking History opens a
paginated list with every chat ID, title, last use and storage tier. The first
sentence of the first user prompt supplies the initial title; Rename preserves
a custom title. **View earlier creations** opens pre-existing jobs, whose
original storage and expiry rules remain in effect.

## Memory and retention

| Idle time since explicit use | Stored user transcript |
| --- | --- |
| Up to and including 7 days | Durable hot file with bounded process LRU cache |
| More than 7 days, up to and including 15 days | Compressed intermediate archive |
| More than 15 days | Compressed local long-term archive |

Opening a conversation explicitly, or adding a user message, updates its last
use and restores the hot tier. Listing, polling, renaming, exporting and reading
job status do not keep an idle conversation hot. Cleanup moves files between
tiers without changing their messages or chat IDs. Private checksummed files
are written atomically before the database locator changes; committed garbage
and stale temporary/orphan files are removed by retryable cleanup.

The user approved compressed local archives while a cheaper storage device is
unavailable. All current tiers remain on local NVMe. Compression is implemented;
lower-cost physical storage and actual storage-cost savings are unqualified.
The future cold directory can be configured with `TULSHE_CHAT_COLD_DIR` on a
private service-owned mount. The corresponding hot/intermediate settings are
`TULSHE_CHAT_HOT_DIR` and `TULSHE_CHAT_INTERMEDIATE_DIR`. Defaults are under
`.data/chat-memory/{hot,intermediate,cold}`. Include those private directories,
the database and required encryption keys in an authorized restore procedure;
they are user data and are excluded from Git.

When relocating the cold tier, pause writes/cleanup, copy its existing namespace
tree with private permissions and verified checksums, then change the configured
directory and restart. The directory setting selects a filesystem location;
it does not migrate existing blobs or configure an object-storage provider.

User-authored prompts and titles persist until conversation, account or project
deletion. Assistant text, research sources and generated media stay in their
canonical jobs/assets and retain their accepted expiry and withdrawal rules.
The archive does not extend generated-output retention or copy expired output
back into a conversation. Missing outputs display their ordinary availability
state while accounting history remains intact.

## Conversation context and privacy

Plain first-party text replies can use the last six text turns, within a
conservative byte/token budget. The server compiles original user messages and
currently available canonical assistant text before quote validation, safety
and immutable admission. The accepted quote records source hashes and the
earliest copied-output deadline. Expiry, withdrawal or a changed source blocks
pending admission and masks dependent output. Media and research prompts,
structured/tool profiles and external-provider prompts do not receive this
automatic plain-text context. An approved video prompt reaches its renderer
unchanged.

Chats are private to their owner within a workspace. Job lists, streams,
downloads, manifests, drafts, project asset views, copied artifacts and account
exports enforce that ownership. Derived exports inherit every source chat's
privacy through bounded server-generated lineage; they do not reuse a source
turn ID. Deleting a source chat withdraws dependent access immediately and
cancels pending work. Retryable cleanup erases eligible content without
changing accepted prices, route pins, settled charges or journal history.
Draft-derived replies and exported artifacts retain source-job expiry and
withdrawal checks, including permitted copies. Publication checks run again
after scanning and settlement lock waits; a lost source rolls back late
result/events and the attempted charge before ordinary cancellation/refund.
One canonical generation per chat turn prevents duplicate inference/charges
when a submission acknowledgement is lost.

## Deployment and verification

Final implementation/UI source: `4b64c2b0651bed0148248bd6a02530c3c4a93cde`.

Backend/native canary source: `97ad80babd9e910f570c882c367d564f6176f319`.
The final UI-only layout polish has separate browser verification; no model
inference was repeated for that visual change.

Migration `047_chat_sessions.sql` adds metadata, turn/job indexes and a storage
garbage queue. The quote erasure trigger permits only the existing narrow
content-removal shape for eligible deleted-chat sources. Public contracts and
TypeScript, Swift and Kotlin models include the new chat API. No native mobile
UI acceptance is implied.

Final source pins, passed scopes, retained failed fixture attempts, native-web
usage and postflight accounting are recorded in the
[sanitized verification summary](../../artifacts/verification/chat-workspace-20261212/summary.json)
and [source map](../../artifacts/verification/chat-workspace-20261212/source-map.json).
Controlled owned-database clock tests verify the 7/15-day boundaries and cold
restoration; they do not claim that 15 calendar days elapsed on the main server.
The native browser canary separately verifies two ordinary text turns and
conversation recall on physical A100 0, within the authorized A100 0/4 pair.
It does not repeat GPU4 media inference or qualify general response quality.

The integrated checks passed **154 owned PostgreSQL tests**, **390 focused CPU
tests**, **1,109 web unit tests**, contracts/SDK generation and TypeScript plus
the production build. The browser lanes passed **13 chatbot checks** (nine
actual-app and four component cases) and **54 legacy checks**. The portable
owned-database runner also passed its ten-case lifecycle smoke. These scopes
overlap and are not a unique requirement count.

The real browser test completed two native 9B text requests on A100 0: 111
authoritative input tokens and 12 output tokens, 40 development credits, no
generation retries. The second prompt omitted the random codename introduced
in the first prompt and recovered it from canonical server-compiled context.
Rename, separate New Chat identity/project, full History IDs, recent titles,
explicit reopen and reload all passed without extra generation.

Read-only postflight verified 971 total jobs, 1,340 quotes, 4,069 journals,
8,312 postings and 252 fiat events. This campaign added two jobs/quotes, four
journals and eight postings; it added no fiat event or credit grant. The wallet
has **54,715 available / 0 held**. All fourteen invariants passed, original rows
were preserved, three new chat tables settled at two sessions/two turns/zero
garbage, and all 18 app services were healthy. Native source/images, runtime
settings, the idle GPU4 cells, the unrelated listener and the existing stash
were preserved. Four jobs and 285 credits observed before this deployment are
separate activity, not this canary; their actor is not inferred.

Failed fixture attempts remain recorded: missing fixture wiring, recursive
synthetic source construction, expiry-error precedence, invalid fixture IDs and
an invalid active-job state. The final owned run passed after their corrections.
Activation first refused DDL through the read-only observer connection, then
refused that observer's read-only identity assertion on a write connection;
neither attempt changed the database. A separately verified write connection
applied only migration047 and restored all services. Initial postflight reads
observed pending archive garbage, a standalone import-path omission and a
timestamp-metadata mismatch in the observer; their read-only failures are
retained separately. The corrected read-only postflight passed with no repeated
inference or financial mutation.

## Reproduce the isolated checks

Use the repository's existing Python/web bootstrap. The PostgreSQL custody
helper requires this exact locally available image:

```bash
docker pull postgres@sha256:ef257d85f76e48da1c64832459b59fcaba1a4dac97bf5d7450c77753542eee94
.venv/bin/python tools/verify-chat-workspace.py --output-dir .data/chat-check
.venv/bin/python tools/contracts.py --check --validate
cd apps/web
npm test
npm run build
npx playwright test --config tests/chat.config.ts
```

The chat runner creates only nonce-owned CPU PostgreSQL resources, uses no
main database or model/provider endpoint, hides GPUs, and removes its container,
network and volume. Keep its evidence directory private. `--smoke` selects only
the ten lifecycle cases. Use a new output directory for each attempt so failed
evidence cannot be overwritten. The browser lane owns port5196 and intercepts
service traffic. A native canary requires a separately checked live deployment;
the CPU commands do not silently perform native inference.

GitHub CI repair remains skipped. The original 193 requirements, independent
human quality/accessibility, authentic provider/finance/cloud resources,
representative economics and fleet acceptance retain their separate scopes.
