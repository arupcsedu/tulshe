# Independent checkpoint after Images, P1/P2, text, payments and Wikipedia

Accepted independent results: Q10–Q13 API76/76 and Images Chromium5/5; original image PNG audit3/3; Q14 fenced-worker5/5; Q15 native-text14/14; Q16 payments64/64; Q17 read-only research14/14; Q18 bounded native speech1/1. Counts describe separate scoped runs, not one release-wide suite. Evidence records candidate/dirty-source caveats. No launch gate is passed by these counts.

The193-row brief matrix currently has78 implemented,94 partial,20 missing and1 user-superseded requirement. Accepted updates are explicit in `tests/verification/requirements/accepted.json`; newer in-flight source is not automatically credited.

Critical remaining work and qualification boundaries:

- P5 safety/observability/key/egress/operator controls and full multi-host restore/chaos/capacity evidence remain unfinished. A complete integrated-source rerun is required after these land.
- One bounded English Ryan native-speech API result is independently accepted for PCM/hash/pins/settlement; listening quality, other controls/locales and failure/device cases remain open. Real songs/effects/video/conditioning and the requested modality/locale quality remain distinct from codec fixtures. The disabled second image model must not be inferred as qualified.
- Public vLLM9B and FLUX2Klein smoke are real, bounded inference. Long-context research27B, representative profile performance, cache isolation and independent quality/safety are still unqualified. The optional SGLang compatibility cell is not a27B research release.
- Wikipedia is one explicit attributed extractive source profile. It does not implement general-web retrieval, reranking, model synthesis or independent fact corroboration. Full citation/coverage/human-audit targets remain open.
- Payment adapters and canonical ledger cycles passed synthetic protocol/crypto and real PostgreSQL checks. Store credentials/trust roots/products, real hosted/device purchases, restore/renewal/proration/acknowledgement and finance reports remain separate; real channels are disabled by default. Apple/Google display/purchase APIs do not silently manufacture cash accounting.
- Expanded web/native project/account surfaces and newly added report formats still require independent acceptance. iOS Mac/Xcode/signing and native device/emulator/assistive/store lanes remain blocked only in their dependent profiles.
- Provider SDK transport cleanup, real eligible vendor adapters/canaries/invoice reconciliation, pretrained training and serving-release/rights-withdrawal integration remain incomplete per the machine matrix.

No known failing case remains in the accepted Q10–Q17 scope. The local SeaweedFS transport still accepts a late signed part PUT after abort until its presign expires; application access is immediately denied and independent retryable cleanup removes those orphan bytes. This limitation is preserved in Q12 evidence.
