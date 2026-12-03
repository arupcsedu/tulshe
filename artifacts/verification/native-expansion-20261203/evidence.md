# Native compatibility evidence

Status: completed mechanical compatibility checks.

This is native protocol, web integration and recovery evidence. It does not qualify model quality, production moderation, safety quality, throughput or SLOs. Required-safety tests have only isolated synthetic HTTP scanner fixture scope. Recorded main safety modes: development.

| Phase | Result | Cases | Native generation POSTs | Charged | Released |
| --- | --- | ---: | ---: | ---: | ---: |
| structured_web_vllm | passed | 7 | 11 | 100 | 40 |
| structured_web_sglang | passed | 5 | 4 | 60 | 40 |
| main_interactive | passed | 5 | 8 | 100 | 0 |
| main_research | passed | 2 | 2 | 40 | 0 |
| cache_web_vllm | passed | 5 | 5 | 60 | 40 |
| cache_web_sglang | passed | 5 | 5 | 60 | 40 |
| main_cache_vllm | passed | 2 | 2 | 40 | 0 |

Passing campaigns: 31 web jobs, 37 native generation calls.
Own passing-campaign totals: 460 charged, 160 released, 0 held. Historical/raw/failed-window calls and the separate failed-window refund are excluded from these web totals.

Original-corpus tests cover two fictional records, contradictory user assertions and a no-match question. They establish neither conflicting-source reasoning, chain-of-thought exposure, live web research nor independent semantic support.

A captured stream may report transport EOF false while protocol DONE, finish and measured native usage completed. These are separate observations. No independent packet capture is claimed. Main research counts rely on journals/checkpoints/native meters when its server counter is unavailable; vLLM server-counter observations are retained only when explicitly supplied.

Historical raw success, CPU gate failures, failed zero-generation windows, and the one-generation SSE failure/refund remain separate evidence records. A successful reconciliation never changes an earlier failed result to passed.

Machine-readable evidence contains only allowlisted own-case metadata, token meters, model pins, proof hashes and cleanup observations. Missing phases and missing fields remain pending or absent.
