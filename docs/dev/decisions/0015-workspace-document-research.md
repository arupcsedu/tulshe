# 0015 — Research from selected workspace text files

The local document route reads selected ready `text/plain` assets from the same
workspace and project. It accepts up to eight strict UTF-8 files, at most 256 KiB
each and 1 MiB combined, and a question of at most 7,872 UTF-8 bytes. NUL is
rejected before a hold. Original BOM, CRLF and Unicode bytes remain unchanged.
Brief captures up to 12 passages; Deep captures up to 24. Each passage is bounded
to 1,600 codepoints. Selection is deterministic lexical matching with an exact
excerpt verifier; no model, search or provider call is made.

The existing provisional 80/350 local research credits and zero-charge outcome
without usable findings are retained. Quotes disclose full partial-result terms.
Honest counters describe documents, input bytes, captured passages and characters.
Capacity reserves CPU file work and zero model tokens/GPU milliseconds.

Auto research with attachments selects the compatible workspace-file route.
Ordinary frozen/live/model/web research rejects attachments it cannot consume.
The current composer retains one Create action, task/model dropdowns and explicit
difficulty. Explicit model choice remains explicit; no file is silently sent to
another route. Uploaded files are bound to quote snapshots containing only asset
ID, checksum, size, MIME and original expiry. Filenames and copied passages stay
out of immutable quote metadata. Quote pins bind the exact local pipeline.

Local source records use `source_kind: workspace_text`, opaque
`workspace-text:<asset-id>#bytes=<start>-<end>` identifiers, the full original file
SHA256 and an inclusive-start/exclusive-end UTF-8 byte range. The retained passage
digest verifies that exact slice. The local source kind is accepted only through
an explicit verifier option; web/model profiles retain their source restrictions.
The API repeats authorization, byte/range, pin, limit and expiry checks before
holds and publication, including after reservation and settlement lock waits.

Report content expires at the earlier of source expiry and normal job retention.
Source deletion or expiry masks future report/replay/account/export reads and
erases copied report, event and quarantine content. Export manifests record source
asset lineage and the document-export marker; direct and branched exports lose
download access with their sources. Unfinished work cancels and releases its hold
once. Completed financial receipts and charges remain unchanged. Eligible quote
content is erased later under the existing migration-026 window.

The web citation viewer verifies the current job and source permission before
showing the filename/excerpt or downloading original bytes. Markdown, HTML and
PDF preserve reference-only sections and the evidence appendix. The existing PDF
font limitations remain explicit. A source-backed quote does not establish the
truth of uploaded statements, semantic entailment or independent corroboration.

Local acceptance uses actual encrypted TXT uploads and the existing cached,
source-pinned offline CPU decoder. Tests use a private copied decoder pin,
nonce-owned PostgreSQL and private memory-backed plaintext scratch; they do not
borrow the main data tree or start models/GPUs. No native-client qualification is
claimed by this backend/web feature.
