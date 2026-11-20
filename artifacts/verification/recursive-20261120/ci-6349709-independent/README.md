# Independent final HD integration CI

`make web-ci` passed against exact commit
`6349709e4c7f43e09db2945979a5458a8f668f30` in the fresh detached worktree
`/raid/arup/tulshe-ci-6349709`. Elapsed: 435.488 seconds.

- Python: 1,400 passed, 293 skipped, one existing warning.
- Web: production TypeScript/Vite build passed; 305 tests passed in 12 files.
- Contracts: 95 schemas, 12 canonical fixtures, 89 shared snapshots and 4 exact price vectors passed, with monotonic SSE and clean regeneration.
- PostgreSQL: five real prior prefixes upgraded through migration033, including concurrent/idempotent upgrade, prior reader/writer compatibility and canonical/financial guards; disposable databases removed.
- Required workload target:20 passed. This is a required additional Make target and is not20 extra unique full-suite tests.

Imported `config.ROOT` is this worktree. Native/vendor opt-ins remained unset.
Only the same35 scoped fixture files (16,966,315 bytes) from the earlier37f CI
were copied, with exact hashes preserved. Shared tooling used requested symlinks;
no whole `.data` link, main private registry or public cell service token was imported.

All 1307 tracked source hashes, candidate, Git tree and clean tracked
status remained identical before/after execution. Source composite:
`448db844f6dd30d6dace51ffe0d7e51d9475a93f14cf8cdc32f9b159798b6e19`. Frozen native whitespace was preserved.

`result.json` contains counts, migration receipt and full log path/hash. Source
manifests and fixture receipt are alongside it. The private log remains at
`/raid/arup/tulshe-ci-6349709/.data/independent-web-ci/make-web-ci.log`. Earlier37f proof is preserved separately.
This CI run did not mutate product source, main services, runtime state, model
controls or GPU cells; live browser/native evidence is a separate proof.
