# Portable rebuild handoff — December 5, 2026

Rebuild code revision `9621c9654a7802b82a73782c2e05bcba5854a130` adds a fresh
CPU installation, authenticated decoder bridge, exact image restoration,
pinned public model downloads and fresh stopped-cell native setup. Follow
[the rebuild guide](../REBUILD.md); its versioned GitHub release supplies the
large image chunks. The small manifest and accepted scan report are also
committed under `infra/gpu/rebuild` for comparison with release downloads.

A clean GitHub checkout created its own virtual environment, tools and web
dependencies, built the application and decoder images, and started a separate
PostgreSQL/API/worker/web stack. API, same-origin proxy and real decoder
isolation readiness passed. The final source passes 277 focused Python checks;
the production web build and all 838 web tests pass.

A separate isolated browser run completed one text and one audio job. The
192,078-byte, one-second stereo PCM WAV passed checksum/container checks and
its downloaded receipt signature verified. Both original jobs were reopened
through the UI with unchanged results and charges. An earlier harness history
selection timeout is preserved; a read-only reconciliation verified the two
originals without creating replacement jobs. Test charges total 80 credits,
leaving 4,920 available and zero held. Shutdown/restart preserved the database,
audio asset and session/object/broker keys. Both test stacks were then stopped;
their private volumes remain available locally.

The archive contains 22 exact images: all 18 installed runtime config IDs for
21 configured native profiles, plus four build bases. Its 19 chunks total
33,712,974,355 bytes; the compressed archive SHA256 is
`0ae5b4d00fd89ba73e013d83b84a842bc13686372a318e8f5b79bb0e9b91dae6`.
The final scan accounts for 61 exact public upstream files and has no unresolved
findings, errors or unsupported formats. Every chunk and the reassembled
archive verified. Docker successfully loaded the result, and all 22 image IDs
were inspected. Image loading started no containers or GPU work.

The fresh native installer has CPU/fake-Docker verification of the actual
21-cell template and 190 public source pins, with explicitly synthetic weight
and decoder fixtures. The native template declares 14 mounted snapshots and
334 files; public download metadata additionally covers FP8, for 15 profiles.
Two small real HTTPS downloads verified production transport and pinned bytes;
full model downloads and a different physical GPU host were not exercised.

The installed app and native GPU services were not restarted. Main runtime and
preparation inventory hashes and the original stash remain unchanged. Native
use on another host requires the documented Linux/UID configuration, A100s at
physical indices 0 and 4, pinned model files and fresh qualification. Private
credentials, user data, datasets/adapters and application weights are absent
from this handoff. Authentic cloud integrations and independent human
acceptance remain separate dependencies. Historical native images are
preserved as binaries; bit-for-bit rebuilding every historical image from its
old source recipe is not claimed.

The [structured local verification record](../../artifacts/verification/rebuild-20261205/summary.json)
records these scopes. The private [GitHub rebuild release](https://github.com/arupcsedu/tulshe/releases/tag/rebuild-20261205)
is published with all 19 image chunks and both metadata files. Every GitHub
asset size and SHA256 matches the committed manifest. An authenticated download
of one complete 1.31 GB chunk matched its hash; the published metadata also
matched bytes fetched from the release's Git tag. The
[remote publication record](../../artifacts/verification/rebuild-20261205/remote-publication.json)
records all 21 verified assets and the exact tag commit.
