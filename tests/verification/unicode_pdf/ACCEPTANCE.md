# Bengali and Latin PDF component verification

Authoring only until the root coordinator reviews the source/tool/font closure
and explicitly releases this finite campaign. Imports start no services, database,
browser, model or decoder. Tests are gated by
`TULSHE_UNICODE_PDF_EXECUTION_RELEASE=1`. The coordinator supplies the already
prepared exact Python dependency environment; this package never installs one.

Use original, independently authored vectors for Bengali conjuncts, dependent
vowels, repha, ZWJ/ZWNJ, Bengali digits/danda, accented and decomposed Latin,
literal markup, internal spaces, and script transitions without whitespace.
Verify exact logical text through independent Poppler extraction, embedded font
and Unicode mapping metadata, pinned font/source/dependency digests, no replacement
characters or PUA leakage, and no supported-script Unicode-escape replacement.
Explicit unsupported-script fallback is checked separately and is not a rendering
qualification for that script.

Generate a finite PDF component fixture with the production TextBlock. Independently
render each same logical string in cached Chromium using only the exact pinned
font bytes, a CSS font size matching the PDF's 96-DPI raster size, and no network.
The DOM uses observed `text-rendering: geometricPrecision` so its advances match
unhinted PDF design units. Default screen hinting rounds advances and accumulates
spacing differences; its original failed comparison is retained separately.
Compare ink crops with bounded translation and antialiasing tolerance; preserve
the expected/actual/difference montage and per-vector metrics. Require deliberately
unshaped Bengali and blank-image negative controls to fail the same comparator.
Logical extraction alone cannot qualify visual shaping. This comparison and finite
image inspection establish component rendering only, not linguistic/human review.

Additional component checks cover hard wrapping, a no-whitespace transition,
combining-cluster adjacency at a long-input boundary, pagination, size/page limits,
and cancellation. Assertions concern independent input preservation and output
behavior; they do not copy the production segmentation or shaping algorithm.

Reuse the existing workspace-documents real encrypted-upload/API/worker/Chromium
campaign on the integrated renderer. Its original source bytes, original download,
JSON, Markdown/HTML/PDF, privacy, revocation and ledger assertions remain in force.
The coordinator owns any changes to that existing harness and its resource setup.
Do not duplicate its PostgreSQL/browser/service environment here.

The component runner owns only a nonce private ignored receipt folder and a
0700 RAM directory. It uses the already cached exact Chromium, pinned font bytes,
ReportLab 5.1.0, uharfbuzz 0.57.0/HarfBuzz 15.0.0, Pillow, and local Poppler tools
(`pdftotext`, `pdffonts`, `pdftoppm`). Record executable/package/source hashes.
Keep environment isolated, CUDA invisible, offline flags set and database targets
explicitly unreachable. Capture unchanged tracked plus untracked source maps.
Run a single owned Node process group; stop/join its owned Chromium descendants,
check cleanup, seal diagnostics, then dispose of exact RAM scratch. Retain failures
and never automatically rerun them. No model, provider, GPU or production-quality
claim is permitted.
