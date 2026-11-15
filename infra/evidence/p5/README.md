# P5 owned implementation evidence

`run.json` records exact owned-source hashes, root candidate SHA and the dirty
shared-worktree caveat. Separate independent acceptance must rerun after final
integration. No production deployment, paid vendor call or key destruction ran.

- Owner suite:44/44, including real OTel SDK export, encrypted trace spool,
  chunked AES-GCM integrity/tenant binding, concurrent rotation, private operations,
  scoped moderation/appeals, policy changes, safe failures and staging controls.
- Promtool pinnedv3.7.3:11rules valid. Collector pinned0.165.0: configuration
  validates offline with temporary synthetic TLS fixtures. Compose config valid.
- `backup-restore.json`: actual encrypted PostgreSQL snapshot/restore across all
  current base tables, matching counts, zero wallet/journal drift and valid job
  pins. Source application data unchanged; its own restore database was removed.
- `writer-failover.json`: real PostgreSQL primary/new-epoch writes, stale/expired
  fencing and duplicate grant recovery. This is not physical regional fencing.
- `queue-drain.json`:41offered/40admitted CPU fixture jobs, one quota rejection,
  one killed owned worker, recovery of the same stream/job, zero held/drift.
- `key-inventory.json`: no unknown retained key references; all six historical
  encrypted safety fixture records authenticate after the coordinator preserved
  their original key versions. Key material stays in ignored mounted files.
- `fleet-replay.json`:15explicit discrete-event planning scenarios using exact
  measured smoke profiles/hashes. Missing/full-size profiles, fleet scaling,
  hardware failures, quality and contracted overflow remain unqualified.

Commands and operational boundaries are in
`docs/dev/runbooks/platform-operations.md`. Current app integration and the final
clean-SHA full regressions are owned by the coordinator and independent verifier.
