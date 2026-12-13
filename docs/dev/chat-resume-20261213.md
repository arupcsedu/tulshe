# Chat creation and continuation fixes — December 13, 2026

New Chat now opens an unsaved composer. Loading the app, reloading, opening
History, or repeatedly choosing New Chat does not create database conversations.
The first Send saves one chat and its first message. A file upload can reserve
the chat/project it needs, but it does not add an empty automatic History entry.

History omits old automatic zero-message entries while preserving their stored
data. Named empty chats and chats with pending or failed user messages remain
visible. The recent submenu pages past old empty entries to find up to seven
actual histories. A new message in an existing history uses that chat's
canonical ID and project, including after reload or Back/Forward navigation.

## Corrected failures

The previous client saved a chat as soon as it opened the blank composer and
again for every New Chat click. It also kept a successfully submitted turn's
idempotency key. Sending identical text/settings later could recover the old
turn/job. Successful admission now consumes that saved intent; a later Send
creates a distinct ordered turn. Pending versioned intents retain their stable
keys for ambiguous requests.

A saved uncertain submission whose turn already has a canonical job is
reconciled by reading and checking that job's quote, chat, turn and project.
Reopening does not re-quote or regenerate it, even after the old quote expires.
The user can then send a fresh message in the same chat.

Chat project identity now takes precedence over delayed workspace project
loading. Quotes use the canonical turn/chat project rather than a generic
composer selection. The composer becomes available after the chat itself is
verified; it no longer waits for every old job response to hydrate. Late job
and upload responses cannot retarget a newly selected chat.

## Verification and deployment

Implementation source: `9104da0daf03491d72671e0ee8935a34a0ce182b`.
The browser fixture now preserves session storage across reload and asserts the
actual submitted project, closing gaps in the previous happy-path tests.

The final isolated checks passed **27 chatbot browser cases** (23 actual-app
and four component cases), **54 legacy browser cases**, **1,109 web unit tests**,
TypeScript and the production build. No cases failed, skipped or were flaky in
the final browser runs. Coverage includes repeated prompts after History/reload,
stale completed intent keys, ordinary and expired lost acknowledgements,
delayed/missing project listings, slow first Send, deferred job hydration,
workspace changes, Back/Forward and the existing video approval workflow.

Only the web process was refreshed. The seventeen other service epochs,
native containers/images and runtime settings were preserved. No backend,
schema, pricing, model or storage policy changed. The existing compressed local
archive policy after seven/fifteen idle days remains in effect.

The ordinary web canary on A100 0 passed: four New Chat clicks and reloads
created no additional blank histories; two identical prompts, separated by
History reopening and reload, completed as two distinct jobs/turns in one new
chat. Both responses used the native 9B route with authoritative usage: 115
input tokens and six output tokens in total. The second quote included canonical
prior assistant context. No generation was retried and GPU4 performed no work.

The two requests charged 40 development credits. Final read-only reconciliation
verified 973 jobs, 1,342 quotes, 4,073 journals, 8,320 postings and 252 fiat
events: two new jobs/quotes, four journals, eight postings, no fiat event or
credit grant. The wallet has **54,675 available / 0 held**. One chat and two
turns were added; schema46 remained unchanged, archive garbage settled to zero,
all fourteen invariants passed and all 18 services were healthy.

The first strict preservation observer refused one changed pre-existing empty
chat row. Its current last-use time is after the baseline and coincides with
the web refresh, but the baseline contains row hashes rather than raw old
fields. Exact changed fields and actor are not independently established.
That strict result remains failed. A separate observer explicitly discloses
this one row, verifies it still has no messages/jobs/quotes and a valid empty
version-one archive, and strictly verifies every other original row and all
financial changes. It does not claim byte-identical preservation of the
disclosed row or silently redefine the baseline. No conversation was deleted.

Earlier browser invocation/fixture-readiness failures and an immediate web
startup readiness probe are retained with their scopes. Final browser runs
passed; no extra native generation was used to correct an observer or fixture.

The [sanitized summary](../../artifacts/verification/chat-resume-20261213/summary.json)
and [source map](../../artifacts/verification/chat-resume-20261213/source-map.json)
record the native continuation check, exact financial reconciliation, retained
observer/fixture attempts and final source hashes. Raw receipts, user content,
credentials and the database snapshot remain private.

Reproduce the browser checks after the normal repository bootstrap:

```bash
cd apps/web
npm test
npm run build
npx playwright test --config tests/chat.config.ts
npx playwright test --config tests/auto-selection.config.ts
```

These browser lanes use owned local ports and intercepted synthetic service
responses. The separately recorded native canary uses physical A100 0, within
the authorized A100 0/4 pair. It does not repeat GPU4 media inference or supply
human quality, broader original193, provider, economics or fleet acceptance.
GitHub CI repair and hosted-check waits remain skipped.
