# Account-export byte envelope

This is an explicitly released CPU/PostgreSQL/Chromium campaign. Authoring and
syntax checks do not qualify any runtime case. The runner requires committed
source, an explicit owned disposable loopback DSN, a cached exact decoder pin,
1.5 GiB free shared memory and 4 GiB free fixture disk. It excludes the main
55432 database and the application's usual 8000/5173 ports. It never starts a
generation worker, model, GPU, remote provider or PostgreSQL container.

The independent Python original manifest is hashed before any upload. JavaScript
constructs the same 26 distinct 20-MiB ASCII originals and checks each hash before
using real upload endpoints. Only the first file uses the UI: the browser aborts
part3 before the API accepts it, reloads, chooses the original file, and checks
that confirmed parts1/2 were each requested and accepted once. The completed
asset keeps its ID and exact hash. All files use the actual pinned offline full
text validator and normal encrypted persistence. The development safety bypass
is explicitly unqualified in each canonical observation.

| Case | Required evidence |
| --- | --- |
| 25 originals | 500 MiB across two owner projects, 13/12 files; actual ready rows, full offline decode and ciphertext SHA/size |
| Account UI | Fresh real local step-up and actual Account export download; 200 ZIP/no-store, server preparation <=120s, browser completion <=150s |
| ZIP inspection | Stream every actual entry; all25 original lengths/hashes, exact authorized asset/project/user scope, safe unique paths and no forbidden session/storage secret fields |
| 26 originals | 520 MiB, projects13/13; canonical413/data_export_too_large, visible UI error and no second download |
| Project exports | Both real260-MiB project archives remain valid; exact13 originals and metadata scope each |
| Foreign caller | A separately freshly verified account receives404 for an owner's project export |
| Side effects | Zero jobs, quotes, reservations, journals, postings, inference attempts, purchases, administrator actions and held credits |
| Production cleanup | Empty account-export/decrypted-artifact scratch after every success/rejection, observed before harness fixture cleanup |
| Owned cleanup | Exact Popen/PID+kernel-start descendants, recorded offline decoder identities, schema and ports disposed; private downloads/scratch and fixture ciphertexts removed after the schema drops |

The API wrapper observes actual ASGI response status, request/response byte
counts, time to headers and full body completion. It does not create or replace
an application response. Decoder instrumentation permits only the exact cached
image's no-network command and cleanup of recorded names. It does not bypass
validation. Archive inspection reads only actual downloaded files beneath the
owned memory-backed downloads directory.

Process RSS/CPU uses 100-ms observations of the API process and owned Chromium
descendants. It reports the measurement boundary and excludes container CPU; it
does not claim a kernel high-water measurement, lifetime CPU after child exit,
concurrent throughput, percentile latency or production SLO qualification.
Original buffers are constructed one at a time, rather than leaving 520 MiB of
source fixtures on disk. Downloaded archives are inspected and deleted inside
the browser case. Failed diagnostics retain hashes/metadata rather than large
plaintext archives. The calling coordinator owns final dedicated PostgreSQL
container/volume/network disposal.

The entry point is `tests/verification/account_export_envelope/browser.py run`.
It refuses execution unless `TULSHE_ACCOUNT_EXPORT_EXECUTION_RELEASE=1`,
`TULSHE_VERIFY_DATABASE_URL` and
`TULSHE_ACCOUNT_EXPORT_DECODE_RUNTIME_FILE` are explicitly supplied. Retries are
disabled. Preserve the first failure; correct and review its cause before any
new runtime campaign. No production constants or timeouts are lowered.
