# 0018 — Disclose hosted-content availability before Create

Status: implemented source decision. Actual API/browser acceptance and its exact
source binding are recorded separately under `artifacts/verification/retention-terms`.
A verification plan alone does not establish runtime acceptance.

The composer should disclose the effective hosted retention cap before creation.
For selected workspace TXT files it should also show the earliest original source
expiry. An accepted document quote and its saved job instead show the exact
accepted `document_source_expires_at`, with the original ISO string retained in
the time element's `datetime` attribute. Visible UTC seconds are a display format;
comparison preserves the API's microsecond precision. The date is an upper bound:
deleting or expiring a source can withdraw its report and derived exports earlier.

Authenticated capability discovery projects the workspace's existing retention
override onto existing capability retention, using the smaller value and copying
all other catalog fields. It does not lengthen plan/source terms, create a policy,
or alter eligibility, model pins, routing, price or rights. Existing absent/null
capability terms remain absent/null. No database migration or public policy-write
endpoint is introduced.

`Quote.retention_days` is an optional response field for compatibility, with the
current typed value restricted to integer days in 1..180. The existing workspace
policy can be longer (up to 3,650 days), but current plan/source capability limits
still cap the disclosed quote at 180 or less. UI validation of this supported
range must not be presented as evidence that every configured retention period
or historical record was executed. Missing or malformed current document terms
must not become an invented default or an unrestricted lifetime.

When a fresh quote shortens the displayed terms, the first Create must stop
before admission and show the real new terms. A second Create uses that already
retained valid quote and idempotency key. Expired or unusable ready document terms
must obtain fresh terms once; they must not loop on the same unusable quote.
Already uncertain submissions preserve their existing quote/key and retry
identity, even if a new availability check would reject a new admission. Ordinary
legacy records where both catalog and quote omit retention remain explicitly
unspecified rather than forcing a misleading refetch or invented retention.

The reviewed verification plan reuses the existing eight-job/four-upload browser
journey. Its HMAC-only fixture control changes only the disposable workspace's
retention override from null to one day after the browser catalog loads, without
changing source bytes or metadata. Expected proof is zero job POSTs/holds after
the real shorter quote, admission of the same quote/key on the second click,
history date preservation after reload, and restoring the override after the
existing cancellation. Expected totals stay 525 charged, 160 released, zero held,
eight admitted jobs, nine POSTs including existing replay and four decoders.

Eight additional fresh-schema API cases are prepared, separate from the browser's
public decoder proof: effective catalog clamps, exact minimum of source expiry
and created-at plus retention, and rejection without holds for unusable inputs or
caller-supplied response authority. Their ready encrypted inputs are controlled
metadata/negative fixtures. The original browser documents are test-authored
verification text, not a real-world research corpus or evidence of scientific
truth. Availability correctness must not be conflated with report quality,
rights approval, linguistic review or native/model qualification.

Portable contract checks pass with 148 snapshots per language. These
TypeScript/Swift/Kotlin codec/compiler checks establish a bounded compatibility
corpus, not iOS/Android device execution, production retention throughput, or any separately recorded actual API/browser outcome. Keep prior failed fixture or preparation
receipts alongside any eventual passing run and bind each result to its tested
source. GitHub CI work, native inference, main-database actions and further
capability activation are outside this decision.
