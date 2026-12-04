# 0027 — Preserve the pinned brief with its operational annotation

The requirement matrix pins the original 193-requirement brief at SHA-256
`347817344b5961641e4ebbafe5595a1de2f1d4e749734e5cea261b986c6bafa9`.
Commit `e01f180fab797e26aa2327847f543e17c6a309ec` added a 423-byte UTF-8
checkpoint paragraph at byte offset 34. The current brief has SHA-256
`6dd4e31193f3da7f89e276b25afda6c307b7c2cab39a3abcb90f1474ea3129d6`.

Keep the current brief, immutable accepted inputs, pinned baseline and historical
audit unchanged. A versioned annotation manifest binds both hashes, the offset
and the exact inserted bytes. The offline generator accepts the original bytes
or this exact annotated version; removing the annotation must recover the pinned
original hash. Every other change fails closed. The manifest itself is pinned,
and generated reports include its digest and the current raw brief digest.

The paragraph records the existing user-authorized physical A100 0/4 allowance
and the development-safety scope. It adds no normative requirement and grants
no requirement, model-quality, safety or production pass. All 193 requirement
IDs and their historical definitions remain intact. Verification uses files
only; Git history and a duplicated full brief are unnecessary at generation time.
