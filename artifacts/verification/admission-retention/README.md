# First-admission retention

New admissions now reject a saved quote whose retention exceeds the current workspace/model cap, before reserving credits. The quote stays immutable; Create obtains fresh terms. Existing accepted job keys still recover their original job after policy tightening or quote expiry, and stricter quotes remain valid after relaxation.

Verification passed on `cd195a77b9a58338079ae46f1916e715988aadcb`: 91 API cases (eight new) and three serial Chromium journeys with 9 + 5 + 4 checks. [current.json](current.json) binds 2164 committed source files, separate journey receipts and complete owned-resource cleanup. Both real PostgreSQL workspace lock orders passed. The browser delivered an unchanged genuine 30-day quote after public settings changed to one day, observed an actual 409 without admission effects, retained its draft, then explicitly accepted fresh one-day terms.

The earlier baseline remains a **failed requirement**, with a successfully completed reproduction: the old backend accepted that stale quote with a 20-credit hold. Exact queued cancellation/replay released all 20 credits with zero charge or remaining hold; cleanup passed.

Final browser accounting is nine jobs, six inference attempts, nine settlements, 120 charged, 60 released and zero held. The previous eight job rows and all 36 private synthetic call rows remain unchanged. The earlier 579-test web/build and 148-snapshot-per-language portable proofs retain exact unchanged inputs; neither was executed again. This local fixture proof does not qualify native models, GPUs, human quality or production capacity, and does not change already-admitted worker retention policy.
