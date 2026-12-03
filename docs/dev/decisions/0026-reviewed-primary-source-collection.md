# ADR0026: Reviewed live primary-source collection

Accepted December 3, 2026 for local implementation and verification. The user
requested real-source research and evidence quality evaluation after the fictional
corpus campaign. Existing Wikipedia approval remains separate. No reviewed
SearXNG deployment is configured.

Add strict profile schema `2.0.0` with discovery `curated-primary-v1`. A private,
owner-only, expiring profile declares exact HTTPS page URLs, topic metadata,
source host/path policies, licenses and bounded retention. It forbids a search
origin and requires an empty query-recipient list. Questions are matched locally;
only reviewed public pages and robots policies are requested. This is an explicit
bounded collection, with partial/empty coverage and no Auto selection.

The initial automated operator review allows four NASA science pages and one
NOAA/NWS page, after actual public-peer TLS, robots and response checks. USGS
robots permitted the reviewed paths, but two page attempts failed securely, so
USGS is excluded from the installed profile. Agency text-use and attribution
rules apply; third-party media, captions, marks and endorsement are excluded.
The local capture maximum is seven days, shortened by workspace/plan retention.
It is not an agency access-log retention promise. Review expires January 2, 2027;
profile withdrawal/expiry and changed component pins fail closed at admission,
every fetch, publication and held release. The signed private-model DENY remains
unchanged and grants no web authority.

Publish source digests, response hashes, exact excerpts, license, attribution,
capture expiry and source-declared publication metadata. Missing or ambiguous
publication data remains unknown. Retrieval time never becomes publication time.
Honor robots access and pacing, cancellation/deadlines and server rate pressure;
never bypass a blocked source or discover an unreviewed search instance.

Keep extractive claims as exact captured substrings. Optional SGLang interpretation
uses at most one local 4K-input/1K-output stage, bound to the original evidence and
encrypted checkpoint. Stable source dates/context help distinguish historical
measurements; volatile retrieval timestamps cannot change inference identity.
Source relation policy v2 adds a narrow source-reported Hubble measurement-range
tension, with affirmative/negated-context controls. It does not decide which
estimate is correct. Saved v1 comparison records remain verifiable.

Evaluate a predeclared real NASA/NWS question set, separating exact quotation
integrity, material-fact coverage, interpretation support, comparison errors and
report-quality rubric judgments. Automated source/gold-rule judgments carry
explicit provenance and cannot set human or production quality qualification.
A fabricated page or fictional corpus cannot establish live-source acceptance.
See [source policy and operation](../../research/primary-sources.md).
