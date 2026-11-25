# 0014 — Research sections bound to captured evidence

Research reports may carry `layout_version: verified-evidence-sections-v1` and
`sections` together. Older saved reports without either field remain readable.
Each section contains exactly `id`, `kind`, `title`, `claim_ids`, `relation_ids`
and `notes`. The nine fixed headings are Executive findings, Background,
Findings, Methods, Applications, Timeline, Risks and tradeoffs, Possible source
discrepancies, and Limitations and open questions.

Executive findings reference the first three retained verified claims. The six
themes partition all claims exactly once, in canonical order within each theme.
Discrepancies reference the existing conflict flags and possible-conflict
evidence relations. Limitations repeat the exact unresolved questions and are
always present. Sections cannot introduce factual prose or arbitrary headings.
The model may select a neutral theme for an exact captured quote during the
existing synthesis call; legacy selections and evidence fallback use Findings.
There is no third model call or increase to search, page, token or stage budgets.

The layout has at most ten sections, 200 claims, 128 sources/relations and 64
limitations of 2,000 Unicode codepoints each. Reference IDs are bounded to 160
characters and valid UTF-8. Layout validation follows source digest, direct quote
and source-relation verification. Both pipeline source manifests include
`report.py`; model, approved-web and live Wikipedia release IDs change. No model
runtime, source-policy approval or native qualification is granted by layout.

Publication rechecks organized reports before and after output safety and inside
a savepoint surrounding result events and settlement. A canonical report digest
binds the original checked bytes across those boundaries, including removal of
layout fields. A late failure rolls back result/validating events and releases
the original hold once. Approved-web reports retain their existing stricter
source authority, retention and budget checks. Other organized reports retain
their accepted source scope, component pins and attempt/evidence budgets.
New accepted release/pipeline identities require section metadata even when both
optional fields have been removed. Research worker leases are checked before and
after credit settlement and in late failure/hold paths. Expiry rolls back writes
without refunding or charging from the stale worker; the next owner may retain
the original report once. Tokenless authorized staff release remains supported.

The browser verifies saved source digests, quote support and section references.
Invalid organization falls back to captured supported claims with a visible
message; unverified added claims and section prose do not appear. HTML,
Markdown and PDF exports resolve the same references and retain the complete
evidence/provenance appendix. HTML and Markdown treat source content as inert
text. Existing PDF glyph fallback uses Unicode escapes where the bundled font
lacks a glyph; this does not claim Bengali shaping or emoji font support.

Local verification uses explicit disposable PostgreSQL and isolated encrypted
data through `tools/verify_feature.py`. It cannot default to the running app's
database. Frozen corpus, injected model transport and actual model execution
remain separately identified. The user directed this wave to implement and
verify features locally without GitHub CI repair.
