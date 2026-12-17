# Hosted text models — December 17, 2026

The Text model picker groups local models and hosted models. OpenAI, Claude
(Anthropic) and Gemini (Google) are visible before provider activation; their
setup entries open account/key guidance and preserve the current model and
draft. They do not represent available model capabilities or start generation.
Once approved server profiles are configured, the picker displays their exact
model IDs and labels, including multiple models per provider. Unavailable
configured models show their reason. Hosted choices are absent from image,
music, video and research menus, and Auto continues selecting local models.

The server integration is disabled by default. Approved private profiles bind
exact models and response aliases, fixed provider origins, private credentials,
destination/retention terms, rate and policy revisions, expiry, execution and
token/call limits, a declared supplier cost ceiling and the Tulshe quote price.
Keys and configuration paths are never sent to the browser. The existing
workspace provider allowlist, paid entitlement, purchased-credit reservation,
input/output safety checks and current private-chat access rules remain active.
Eligible recent context from the same chat is bounded to the selected model's
input limit and requires consent to the exact provider handling terms.

OpenAI uses Chat Completions. Claude uses native Messages; Gemini uses native
`generateContent`. Gemini's visible and thinking tokens count together toward
the output reservation; cached prompt tokens are not counted twice. The
integration publishes visible answer text, not internal thought content.

A durable intent precedes the single provider POST. A completed response is
bound to its request, model, scope and authoritative usage through a compact
completion digest written atomically with the original response. Publication
and settlement recheck this receipt and the current policy, including after a
safety hold. Purging response text retains the compact receipt and anti-replay
record. Timeouts or uncertain acceptance preserve the original operation and
reservation; they never trigger another generation request. Supplier invoice
amounts remain unknown until independently reconciled, even when token usage
is available.

## Verification and current activation

Deployed source: `04c06d4`. The current server has no hosted profiles enabled.

| Check | Result and scope |
| --- | --- |
| Web units | 1,184 passed; TypeScript and production build passed. |
| Hosted-model browser cases | 10 passed with intercepted HTTP: setup/draft preservation, catalog loading, all three configured first replies, a second reply in the same chat with fresh consent, unavailable models, attachments, Enter guards, changed profile rejection and lost-ack recovery without another generation. |
| Existing chat browser regressions | 61 passed. |
| Backend/gateway/CLI CPU cases | 223 passed with synthetic transports: 35 hosted profile cases, 72 existing text-gateway cases, six MCP cases, 63 native Gemini cases, 12 completion-receipt cases and 35 CLI cases. |
| Same-chat context CPU cases | 13 passed; exact destination consent, Unicode input bounds, same-chat scope and existing local behavior. |
| Owned PostgreSQL integration | 38 passed: 12 hosted text cases, ten existing provider cases and 16 chat job cases. All suppliers were mocked; the existing media cases used the pinned isolated CPU decoder. Disposable database container, volume and network were removed. |
| Public contracts | 160 schemas, 14 canonical fixtures and 157 shared snapshots passed; generated contracts clean. |
| Actual deployed UI | All three setup choices passed in the running app. Draft and selected model stayed unchanged; no chat, quote, job, model preparation or generation was submitted. One fixture login and reads only. |
| Deployment custody | 63 checks passed and all 14 global invariants clear. All 25 native cell identities, images, states and startup epochs preserved on physical GPUs 0/4; original text/video profiles ready. All 18 services alive, with only the two APIs, provider worker and cleanup restarted. The other 14 service identities and all 11 original pool settings are unchanged. Migration 049 added only the separate CPU/remote text pool. |

See the [sanitized verification artifacts](../../artifacts/verification/hosted-text-models-20261217/summary.json).
The owned tests exposed and fixed two integration problems: the old media-only
provider pool could not reserve text context, and a cancellation activity check
could refund an uncertain original provider request before status recovery.
Earlier failed runs are retained privately. Existing test fixtures were updated
to include current required video formats and sufficient scene detail; no
prompt or format requirement was relaxed.

No real OpenAI, Claude or Gemini credentials or approved hosted profiles were
provided in this session. Hosted activation and one completed real prompt per
provider remain dependent on those credentials, account/model access, quota,
approved handling terms and spending limits. Mocked protocol tests and visible
setup entries do not establish a working hosted account. No subscription or
API credits were purchased, and no real hosted generation was attempted.

The [setup and billing guide](../dev/runbooks/hosted-text-models.md) links the
provider account pages and the disabled configuration template. A monthly
consumer chat subscription is not required; API usage has its own account and
billing. Current eligible OpenAI/Claude plans may include API credit benefits;
Gemini has limited free API access for eligible models. These benefits do not
replace an API credential or override the account's model limits.

The [deployed read-only UI verifier](../../tests/verification/hosted_text/README.md)
permits only one existing fixture login and reads, blocking other mutations and
remote hosts. It never submits a chat turn, quote, job or provider request.
