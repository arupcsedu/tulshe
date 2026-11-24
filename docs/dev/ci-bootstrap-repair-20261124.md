# Pinned CI tool acquisition — November 24

Source `aa61d41c7b54117b6286de70ed83297100b191d3` restores a bounded
download path for the existing FFmpeg 7.0.2 archive. The previous namespace-fix
[push failed before tests](https://github.com/arupcsedu/tulshe/actions/runs/45471588578):
four upstream connection timeouts ended tooling installation. No backend, web,
Chromium or Temporal result is attributed to that run.

The helper tries the immutable GitHub release mirror first and the original
upstream only after a fetch failure. Archive and both executable checksums remain
unchanged. Each source has a bounded network budget. A checksum mismatch stops
acquisition; it does not trigger fallback. Existing tools must match both pins.
The helper validates archive members and stages the two binaries before atomic
installation without replacing an existing target. It rejects configured app
checkouts and writes a bounded diagnostic receipt in clean CI checkouts.

Local verification passes 343 CI/contract safeguards: 301 CI cases, including
31 acquisition and 21 independent review cases, plus 42 contract cases. The
combined JUnit result has zero failures, errors or skips. Separate real-archive
scratch installs verify both executable hashes, cache reuse and cleanup. The
committed CLI also downloaded the archive through its actual closed URL in a
clean temporary checkout, then reused that cache without another download.
Main toolchain files stayed unchanged.

The earlier calculator repair
[push failed one regression control](https://github.com/arupcsedu/tulshe/actions/runs/45468236525)
after 3,506 Python passes. Its default-namespace control could reach CI's worker;
the [namespace follow-up](calculator-namespace-isolation-20261124.md) fixes that
isolation and passes with an active default poller locally. Both failed push
receipts are preserved verbatim. Earlier dated notices retain their original
observation scope; they do not override these completed outcomes.

Evidence is in [the bootstrap packet](../../artifacts/verification/ci-bootstrap-repair/),
with prior push receipts in
[GitHub evidence](../../artifacts/verification/github-ci/). The exact metadata
push following this snapshot still requires its complete hosted test result.
Its observer checks downloaded artifacts, JUnit modules, source hashes, all eight
Chromium tests, actual calculator Temporal closure, MCP accounting, bounded
diagnostics and owned-resource cleanup. A passing older head does not qualify it.

Production app/MCP source remains at deployed `108a137`; no application restart,
model activation or GPU action is required by this CI repair. The last runtime
observation remains explicitly dated November 24 at 18:05:59 UTC. Only physical
A100s 0 and 4 are configured. Unrelated allocations remain untouched.

The 193-row matrix stays 145 implemented, 47 partial and one superseded, with no
new qualification. Remaining work depends on actual native model/parser and
hardware qualification, approved research sources, compatible media/training
rights, policy decisions, human evaluations, managed platforms, fleet evidence
and measured kernel/fiat economics. iOS/Android-dependent acceptance stays
excluded. See the [execution queue](execution-queue.md).
