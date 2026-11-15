# ADR 0002: discrepancies between supplied design sources

Status: recorded; preserve both sources without silently changing promises.

The brief repeatedly describes a 59-page design report and a 20,000-paid plus 200,000-free deployment case with 80-GPU hybrid and 152-GPU owned alternatives. The actual supplied `docs/multimodal_ai_platform_design.pdf` has **52 physical pages**, with numbered content through page 48 (`pdfinfo` and `pdftotext -layout` checked 2026-11-14). Chapter 9.3 defines 100/1,000/6,000 paid-account planning scenarios and 1,500/10,000/60,000 active Free accounts. The 20,000/200,000/80-GPU/152-GPU assumptions do not occur in that PDF.

Versioned resolution for local implementation: retain the exact brief figures as separately labeled stress-test inputs, not as measured capacity or as values attributed to the PDF. Retain the PDF's economic scenario table independently. No benchmark or GPU purchase result is established by either document. Deployment hardware observed on the user's node must be inventoried separately. A later source revision can add the missing larger fleet scenario with a new planning version; it must not overwrite accepted quotes or pretend prior tests were run.

The brief names Chapters 8–10 as plan/economics/hardware guidance; the actual PDF Chapter 10 covers security/privacy/launch, while GPU placement is Chapter 3.4 and the pilot bill of materials is Chapter 11.3. References in implementation documentation use actual section titles where the intended chapter is ambiguous.

The supplied plan defines no specific first-party sound-effects credit price. Local `effects-standard` uses a documented deterministic engineering fixture with 50 credits to exercise the mode. It remains `qualified: false`; production effects need an independently costed SKU and a distinct approved price-book revision.
