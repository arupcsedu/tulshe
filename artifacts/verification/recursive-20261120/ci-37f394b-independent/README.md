# Independent committed-candidate web CI

`make web-ci` passed against commit
`37f394b80310c1318d109cc945ddd5436e95424b` in the fresh detached worktree
`/raid/arup/tulshe-ci-37f394b`. Elapsed time was 411.896 seconds.

- Python: 1,310 passed, 293 skipped, one existing warning.
- Web: production TypeScript/Vite build passed; 301 tests passed in 12 files.
- Contracts: 95 schemas, 12 canonical fixtures, 88 shared snapshots and four exact
  price vectors passed, including monotonic SSE and clean contract generation.
- PostgreSQL migrations: five real prefixes upgraded through migration 033;
  concurrent upgrade, prior reader/writer compatibility, financial guards and
  idempotent re-upgrade passed. All disposable databases were removed.
- Required workload target: 20 passed. This is a separate required Make target
  and should not be added to the full-suite count as unique tests.

The imported `services.api.config.ROOT` resolved to this worktree. Native/vendor
opt-ins were unset. Tool directories and web `node_modules` used the requested
existing symlinks. Only the declared 35 fixture files (16,966,315 bytes) were
copied from the prior isolated CI tree and verified by hash. No whole `.data`
link, public cell service token or main private registry was imported.

All 1,288 tracked source-file hashes, Git tree, candidate and clean tracked status
were identical before and after execution. Source composite SHA-256:
`58cde51c6b3a288f2dbf19cd30ee34fccb71915ca2d30d5a7cec94e7f9f8ce0a`.

`result.json` records the exact command, counts, migration receipt and log hash;
`source-before.json`, `source-after.json` and `prerequisites.json` retain the
independent inputs. The complete private log remains at
`/raid/arup/tulshe-ci-37f394b/.data/independent-web-ci/make-web-ci.log`.
No product source, main service, model-control row or GPU runtime was changed.
This default CI run is separate from opt-in native, supplier and device/client
qualification.
