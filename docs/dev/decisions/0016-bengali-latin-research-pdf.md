# 0016 — Shaped Bengali and Latin research PDFs

Research PDF exports must display supported Bengali and Latin text as readable
glyphs and preserve its logical text for copying and extraction. The previous
Vera-only renderer escaped Bengali codepoints. Markdown and HTML already retain
their original Unicode text.

The renderer uses the existing pinned ReportLab 5.1.0, adds pinned
`uharfbuzz==0.57.0`, and bundles unmodified Lohit Bengali and DejaVu Sans fonts
with their license notices and a checked hash manifest. Font coverage is explicit;
unsupported scripts keep an escaped fallback. This is a left-to-right Bengali
and Latin component; it does not claim general bidirectional, CJK or emoji support.

Text is shaped in font/script runs. Line wrapping preserves HarfBuzz cluster
boundaries and combining-mark, virama and joiner relationships, including mixed
scripts without whitespace. Logical UTF-16BE PDF ActualText is retained separately
from shaped glyph codes so ligatures do not corrupt copied or extracted text.
Document content remains inert text with no executable PDF actions or fetched
resources. Existing report/evidence, page, byte, cancellation and settlement
boundaries still apply.

Verification begins in a separate private virtualenv, preserving the running
application's Python environment. It checks actual shaped glyph output, exact
logical text extraction, cluster-safe wrapping, original font identity and
packaged font/license availability. Independent tests compare a PDF raster with
a Chromium reference using the same font bytes and include deliberately broken
controls. The integrated browser journey uploads original encrypted text, runs
the real local document workflow and downloads the normal priced PDF export.
These component checks do not establish native-speaker quality, PDF/UA compliance,
model capability or production qualification.

The initial feasibility proof is private under `.data/unicode-pdf/spike/` and
preserves its initial environment and punctuation-mapping failures alongside the
corrected output. Accepted integration evidence is recorded separately after
actual checks complete.

Primary dependency references are the
[uharfbuzz release](https://pypi.org/project/uharfbuzz/0.57.0/) and
[ReportLab 5.1 notes](https://docs.reportlab.com/releases/notes/whats-new-51/).
The exact installed library code and observed behavior control implementation;
the feasibility receipt binds their hashes and the downloaded wheel hash.
