# Declared native media envelope evidence

Three fresh public-web jobs passed in Chromium on the unchanged restored GPU4
runtimes, with one Create and one native attempt per case:

| Case | Declared envelope | Actual output | Native generation wall time |
| --- | --- | --- | --- |
| Instrumental |60 seconds,ACE8 steps |60.000s,stereo48kHz PCM16,11,520,044bytes |2.164s |
| Original English lyrics |60 seconds,ACE8 steps |60.000s,stereo48kHz PCM16,11,520,044bytes |2.243s |
| Stock Ryan speech |1000 input characters,60-second maximum |57.520s,mono24kHz PCM16,2,761,004bytes |93.641s |

Each output played fully at normal1x speed and its downloaded SHA256 matched the
accepted manifest. Independent checks read every PCM frame, checked nonempty
signal energy and repeated full FFmpeg decode through the exact pinned isolated
decoder. Distinct lyric/instrumental inputs produced distinct waveforms. The
accepted nested input, explicit parameters and immutable model/runtime pins were
checked; music's unchanged seed42 profile default is recorded separately from
explicit quote parameters.

[summary.json](summary.json) contains the manifests, independent probe metadata,
browser-report hashes and financial observations. Each job has one outbox attempt,
one settlement journal, cleared execution lease, zero held credits and acknowledged
runtime purge. Global journal imbalance, wallet projection drift, unsettled
terminal jobs, runtime purge backlog and deletion backlog were zero.

GPU4 device-total memory peaked at37,281MiB. Those samples include idle resident
cells. Native Torch peak allocations, generation wall time, browser elapsed time
and device totals are different measurements; per-process kernel GPU-seconds and
landed cost remain unknown. The bounded sampler was stopped after the campaign.

These are two technical music samples and one maximum-input TTS sample. They do
not establish P95 latency,98% yield,human lyric ordering/intelligibility,Bengali,
full spoken-prompt completion or production qualification. Speech duration is a
maximum and the existing quote discloses that generation can stop before every
word is spoken. Current profiles remain `qualified:false`.

Original synthetic inputs and lyrics are under
`tests/verification/media_envelopes/inputs.json` with a CC0 dedication. No real
person's voice/reference or third-party lyrics were used. The opt-in browser
source is `apps/web/tests/browser/backend-media-envelopes.spec.ts`; invoke only
inside a coordinator-reserved GPU4 window with `TULSHE_WEB_MEDIA_ENVELOPES=1`.
The independent no-inference collector is:

```sh
.venv/bin/python tests/verification/media_envelopes/collect.py
```

Private WAVs, raw Playwright report and sampled device telemetry remain under
`.data/media-envelopes/`. Their hashes are retained in the summary; large media
bytes are not committed. An initial collector mismatch about the nested input
envelope was corrected without any model replay; that history remains explicit.
