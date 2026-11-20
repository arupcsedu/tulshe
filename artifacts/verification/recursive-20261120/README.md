# Recursive backend/web verification — November20

Accepted product source: `6349709e4c7f43e09db2945979a5458a8f668f30`.

- [Independent complete web CI](ci-6349709-independent/result.json):1400 Python passes/293 explicit skips,305 web tests and production build,95 schemas/89 shared snapshots, five actual database upgrade prefixes and20 workload tests. All1307 tracked source hashes, Git tree and clean status unchanged.
- [Fresh real-service Q0](q0-20261120T144025Z/run.json):141/141 using actual API/PostgreSQL/Temporal/S3; source unchanged and owned generic workers restored. No GPU call.
- [Current portable v5 contracts](contracts-v5.json):267 roundtrips/89 typed snapshots and85 previous-consumer reads per language across TS, Kotlin/JVM and Linux Swift. Native SDK/devices remain excluded.
- [Actual main upscaled720 video](../video720/actual-web/20261120T143427Z-2f77fb/result.json):36 canonical checks, one Create, full normal playback/downloadSHA, independent121-frame H264/AAC stereo decode,225 credits settled once and acknowledged native purge. Engineering upscaling; no native720, quality, latency-percentile or production qualification.
- [Actual video editor reuse](../video720/editor-reuse/20261120T145148Z/result.json):29 checks, existing source trimmed to two seconds, one5-credit CPU export,48 decoded frames, normal playback/downloadSHA, unchanged original/source lineage and zero new uploads/inferences.
- [Independent native lifecycle](../video720/independent-lifecycle.json):65 CPU checks include actual fake-child subprocess cancellation, forced termination, parent-crash lock custody, durable fence and active-purge receipt preservation.
- [Focused API component custody](video720-api/components-result.json):53 CPU/PostgreSQL cases; no model or GPU call. The initial synthetic120-frame fixture failure is retained beside the corrected121-frame result.

[Execution report](../../../docs/dev/recursive-execution-20261120.md) indexes the remaining recovery, research, private CPU, music, text/structured/FP8 and media-envelope packets. The [current193-row requirement matrix](../requirements/current-requirements.md) derives the remaining queue. Native-client work is excluded without being marked passed.

Earlier `ci-37f394b-independent` records1310 Python passes/301 web tests at that older source. Other dated integration candidates and initial fixture-setup failures remain preserved. Denominators overlap; do not add focused cases to full-suite totals. V4 portable receipts retain their original264/88/84 counts; current v5 results above are separate.

Runtime snapshots retain their dates and collector hashes. Initial observations from the wrong S3 health path are preserved as harness history; the corrected collector uses `/healthz`. Post-Q0 tombstones remain pending while already-issued upload links expire; access is revoked and repeated transport deletion continues until the last link expires. The final availability snapshot follows this normal cleanup window and is separate from model quality qualification.


[Final readiness](runtime-20261120T145624Z.json) passes:15 managed services,12 native GPU cells,13 available native/research profiles and private CPU serving; zero active jobs/leases/held credits or financial/purge/deletion backlog. [Execution summary](execution-summary.json) records completed packets, exact proof paths and remaining gates. The original four historical audit inputs remain byte-identical; current matrix integrity is checked separately from application/model qualification.
