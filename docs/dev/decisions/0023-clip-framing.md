# Optional clip framing

The existing editor scales each image/video to cover its canvas and crops from
the center. Original C3 permits lightweight crop/trim editing. Add optional
position anchors so a user can retain an off-center subject, while preserving
the accepted center default and unchanged originals.

`TimelineClip.framing` is an optional closed object with required strict integer
`x` and `y` in 0..1000. Zero selects the near edge of available crop travel, 500
the center and 1000 the far edge. Explicit null, coercion, unknown fields and
framing on an audio-only clip reject before admission. Omitting the field keeps
the previous serialized clip and exact previous crop filter. Reset removes the
optional object. New SDKs accept legacy clips and preserve existing Kotlin
positional and Swift labeled constructor calls. Portable checks compile the
unchanged client helpers without claiming device acceptance. Older readers are not qualified
to interpret a newly framed snapshot.

After existing scale-to-cover, explicit positions use
`2*floor((iw-ow)*x/2000)` and `2*floor((ih-oh)*y/2000)`. Coordinates round down
to even luma pixels for YUV420 chroma alignment, including odd available travel.
Only that canonical expression enters the existing closed decoder recipe;
caller-authored filters, zoom and animated movement remain unsupported. The
pinned decoder image and dependencies do not change. Explicit framing joins
per-source manifest lineage without altering original checksums.

Compact horizontal/vertical keyboard sliders sit under each image/video clip's
Framing disclosure. Changes use the existing edit path: retain a scoped local
draft, invalidate unsent pricing and save a new optimistic revision before a
fresh export quote. Submitting/uncertain attempts retain the original quote and
idempotency key and lock edits. A subsequent timeline revision never rewrites
an accepted quote or job. Existing source authorization/expiry, admission,
publication, audio settings, duration/pixel limits and five-credit pricing stay
authoritative.

Acceptance requires strict API/client/recipe/portable checks, actual host and
authenticated broker rendering, independent full-decode landmark and rounding
checks, exact master WAV samples, and an owned PostgreSQL/API/Chromium journey
covering draft/revision/recovery/cancellation/accounting/cleanup. Synthetic
original media proves these mechanics only; it grants no model, human quality,
native device, performance SLA or production-capacity qualification.
