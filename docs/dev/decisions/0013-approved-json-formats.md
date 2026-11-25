# 0013 — Approved JSON response formats

The first feature in the November 24 local implementation wave generalizes the
two existing JSON presets into a declarative approved-format registry. The
composer keeps its current response-format dropdown and one Create action.

An operator may configure `TULSHE_JSON_FORMAT_REGISTRY_FILE` with a bounded
regular UTF-8 file containing exactly `version: 1` and a `formats` array. Each
entry contains exactly `label`, `instruction`, `schema`, and `fixture_value`.
Limits are 16 entries, 1 MiB per file, label 96 characters, instruction 4,096
characters, schema 32 KiB, and fixture value 32 KiB. The existing local JSON
schema subset remains authoritative: closed root objects, typed bounded
properties/arrays, finite values, nullable fields, enums and constants. Schemas
cannot fetch references or execute code. The fixture value must satisfy its
schema and only supplies explicit synthetic-test responses.

Registered numeric literals and integer-valued outputs must be within the
JavaScript safe integer range (±9,007,199,254,740,991); noninteger numbers must be
finite. Integer schema fields require explicit safe minimum and maximum bounds.
This prevents a valid backend value from silently changing when copied in the
browser. The legacy presets contain only strings and retain their schema bytes.
The native parser keeps its existing stricter lexical integer/float distinction
for numeric enum/constant checks. Browser validation uses JSON number semantics;
every server-validated published value must pass both before it can be copied.

A definition's SHA256 is computed over canonical UTF-8 JSON of
`{"version": 1, **definition}`. Its ID is `registered-json-<full SHA256>`.
Changing any definition field therefore creates a different ID. Removal prevents
new quotes, admission and publication under the removed authority. A malformed
custom registry hides custom formats while preserving built-in formats.

Existing answer/outline IDs, hashes, version-one profiles and saved results keep
their behavior. Registered public profiles use version two and add exactly
`format_sha256` and `schema_json` to the existing pinned profile fields.
`schema_json` contains the exact canonical UTF-8 schema text whose bytes match
`schema_sha256`; this avoids cross-language numeric serialization differences.
Catalog descriptors retain the five existing public fields. The catalog allows
up to 18 qualified formats. Caller-provided schemas and arbitrary endpoints
remain unsupported.

The selected runtime must separately qualify the exact schema, tokenizer policy,
parser settings, model, template and runtime pins. Registration grants no native
qualification. Model calls, quote/hold boundaries, complete-only publication,
cancellation/refunds and unknown-attempt recovery retain existing rules.

The API, worker and browser validate the same schema subset. The browser verifies
the embedded schema digest and accepted profile before rendering or copying a
complete result. SDK object carriers preserve all registered fields losslessly;
legacy answer/title/bullets constructors and conveniences remain available.

`contracts/fixtures/registered-json-formats.json` defines two synthetic examples
(action items and classified extraction). They test the interface; they do not
supply native model or production-quality evidence.

The user directed this wave to implement features and verify locally, without
spending time repairing GitHub CI. Native verification uses only physical A100s
0 and 4 when admission and available capacity permit; unrelated workloads remain
untouched. iOS/Android application acceptance remains excluded, while generated
SDK wire compatibility is checked locally.
