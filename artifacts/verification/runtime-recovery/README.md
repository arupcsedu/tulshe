# November20 runtime recovery

The ten canonical GPU containers from the November16 stop inventory resumed with
the same container identities, immutable images and configuration fingerprints.
Initialization was serial within each shared device and parallel across GPUs
0/1/2/4. Display GPU3 and every stopped rollback cell were excluded. All ten
authenticated readiness checks passed; no image rebuild, model download or
configuration/price/pin update occurred.

[recovery.json](recovery.json) records the preflight, exact IDs/image digests,
device assignments, configuration hashes and startup checks. Before restoration,
there were no active jobs/leases or compute applications and all four device
mutexes were free with no poison fences. The complete ready snapshot finished
at `2026-11-20T11:12:58.638367+00:00`.

[smoke.json](smoke.json) records **seven fresh Chromium cases**, each with one
public Create: Qwen text, FLUX image, bounded model Research Brief, stock TTS,
ACE instrumental, MOSS effects and Kandinsky SD audiovisual. Six jobs completed;
the narrow Research Brief correctly remained partial with captured sources.
Media/image outputs passed browser playback/preview and downloaded SHA256 checks.
Each job has one outbox attempt and one canonical settlement journal, no held
credits and acknowledged runtime purge where applicable. Global unbalanced
journals, wallet projection drift, unsettled terminals, purge backlog and deletion
backlog were zero at collection.

Conditioned image, native audio and Wan were loaded and checked against their
exact authenticated health and component pins. Their prior output proofs remain
preserved; no conditioned generation or45-minute Wan job was repeated. Browser
evidence is Chromium only and does not qualify human quality, lip-sync, statistical
yield, latency/SLO, production safety or fleet capacity. Main application processes
were kept running while separately owned source changes were in flight; these
results are not relabelled as verification of that newer candidate.

GPU0 was subsequently handed off for a bounded separate-process CUDA attribution
probe; GPU2 was handed off for the coordinator's isolated FP8 maintenance packet.
The dated ready snapshot and smoke outcomes remain historical observations during
those later scheduled operations.

The source action is `tests/verification/runtime_recovery/recover.py`. Its default
is a preflight for the specific all-stopped inventory; `--run` resumes those same
cells and refuses active work, occupied devices, missing mounts or changed pins.
Do not rerun it against already resident cells. The no-generation collector is:

```sh
.venv/bin/python tests/verification/runtime_recovery/collect.py
```

Private raw Playwright reports are under `.data/runtime-recovery/`; their hashes,
case names and results are retained in the public summary. One initial anchored
test selector matched no tests and submitted no jobs; its corrected selection
then passed. It is retained separately from application/model results.
