# 0022 — Disclose upstream availability before Export

Export quotes now persist an optional `export_source_expires_at` response field
before the immutable quote is inserted. For editor exports, the value comes from
the existing authorized `editing.source_expiry` calculation. It is the upper
bound imposed by the selected report or timeline/master sources. The same field
is returned to the caller and retained with a saved quote; caller input cannot
supply or extend it.

The export UI labels three separate values: price validity, hosted retention
after publication, and the upstream source availability limit. The original ISO
timestamp is retained in the time element. Source deletion or expiry can remove
access earlier. The source limit does not guarantee continued availability and
is not an output deadline derived from quote creation: normal output retention
starts at publication, and existing worker logic caps it against its sources.

Older saved quotes may omit the additive field. Missing or malformed metadata
is explicitly unspecified, with no invented date or promise to obtain a new
quote. Existing uncertain Export recovery retains the original quote and key.
No request authority, worker/admission policy, reservation, pricing, migration,
dependency or model behavior changes.

The optional field is generated across OpenAPI/internal schemas and TypeScript,
Kotlin and Swift DTOs. Compatibility vectors cover present and absent metadata
and a wrong primitive type. Actual verification retains the existing three
Markdown/HTML/PDF exports, their real downloads and source withdrawal checks.
One lost admission response must replay the original quote/key without another
export quote or job. API cases independently derive report/media/master minima,
verify persistence and source authorization, and reject request-side authority.
Exact results, source bindings and cleanup are recorded in feature evidence.
