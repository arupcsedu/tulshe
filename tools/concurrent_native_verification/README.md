# Native concurrency evidence verification

These tools verify existing evidence from the separate [browser campaign](../concurrent_native/README.md). They do not submit jobs, fund wallets, migrate databases, start models, sample GPUs, or replay a refused request. SQL uses a repeatable-read, read-only transaction against the existing loopback `tulshe` database. Decode is a separate explicit operation using two bounded offline CPU sandboxes.

The qualified run used frozen source hashes recorded in `qualified-source-refs.json`. This portable package parameterizes machine paths and pins; its synthetic CPU tests do not confer native qualification on those portability edits. Preserve the original evidence and source receipts when reproducing a run.

Run the focused synthetic checks without services or GPUs:

```sh
python3 -m unittest discover -s tools/concurrent_native_verification -p 'test_*.py' -v
```

Use each script's `--help` for the exact flags. Help/import performs no SQL, admission, decode, sampler, or model action.

| Tool | Purpose | Required explicit execution marker |
| --- | --- | --- |
| `verify_main.py --mode capture` | Capture actual initial counts, row hashes, wallet, deployment and readiness | `MAIN_SQL_BASELINE_ONLY` |
| `verify_main.py --mode verify` | Accept exactly four original completed browser cases | `MAIN_SQL_VERIFY_ONLY` |
| `verify_combined.py --mode verify` | Accept the narrowly defined original guarded attempt plus one untouched two-case continuation | `MAIN_SQL_VERIFY_ONLY` |
| `decode_combined.py` | Fully decode the two original downloaded MP4s after combined SQL acceptance | `TWO_PINNED_CPU_VIDEO_DECODES_ONLY` |
| `summarize_combined.py` | Join accepted proofs, both original browser sessions and closed NVML sample files | `PINNED_ORIGINAL_COMBINED_CONCURRENCY_SUMMARY_ONLY` |

SQL commands require the canonical `--root`, a private `--evidence-root` beneath that root's `.data`, `--runtime`, its SHA256, expected source HEAD, script SHA256 and expected database system identifier. Capture additionally requires the actual `--expected-available` balance, at least 500 credits and zero held. The database remains scoped to the project's loopback port 55432, database/role `tulshe`; ambient `PG*` or `DATABASE_URL` selectors are refused. Runtime JSON and credentials stay private and are not part of this package.

Verification joins a hash-pinned original baseline, plan and harness to the original raw/input files, durable once-only intents, dispatch journal and current SQL. The combined path also requires hashes of the closed original partial raw/input/journal. It only accepts the recorded `GPU4_NOT_RECENTLY_ACTIVE` refusal before the original text job fetch, its unused quote, and the two originally unoffered wave-2 definitions. It requires exactly three completed jobs, four quotes, six ordinary journals and 470 charged credits; the final wallet must equal the original baseline minus 470, with no grants or other funding changes. It preserves the original failed campaign. Expired unused-quote content may differ only by the exact documented retention erasure; price, pins and request hashes remain immutable.

Canonical container IDs, images, PIDs, start epochs, restart counts, Config and HostConfig remain exact. Docker's Mounts output may appear in another order. At most six Mounts are permuted, and exactly one complete original configuration SHA must match the baseline. Actual current raw-response/configuration hashes are reported separately from baseline-equivalent hashes; fresh full Docker GET bytes are retained privately. No other arrays or values are normalized.

Decoder commands additionally require exact local decoder-runtime SHA256 and image identity, and the combined verifier's source SHA256. The two original downloads must match browser receipts, SQL manifests and byte hashes. The current decoder client source remains pinned; configuration scopes the sandbox to CPU, no GPU, no network, bounded dimensions/tracks/frame count and a 45-second limit per original video. No decode is performed by SQL or summary commands.

Summary commands require exact SQL/decode proof hashes and both closed sampler configurations, start/final manifests and sample-file hashes. They check host boot, physical GPU 0/4 UUIDs, monotonic clocks, energy counter continuity and the saved post-journal activity receipt. Output distinguishes host callback latency, authoritative token usage, logical allocation overlap and sampled physical-device activity. Whole-device energy windows use actual inner sample endpoints and are not attributed to requests. Exact simultaneous kernels, per-request GPU time/energy, operating cost, production SLOs and human quality remain unqualified.

Inputs must be owned, mode-0600 regular files without symlinks in an owned mode-0700 evidence directory. Outputs use exclusive creation; use a fresh evidence directory for another campaign. Keep private database row hashes, Docker inspection/environment, session records, original media, physical UUIDs and runtime files out of Git. Publish only deliberately sanitized result artifacts and their original-evidence hash references.
