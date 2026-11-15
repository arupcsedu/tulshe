# Native media runtimes

The first ready native audio profile is `speech-qwen3-06b`, the official public ungated `Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice@85e237c12c027371202489a0ec509ded67b5e4b5`. Its Apache-2.0 model card was checked before staging. Selected files total2,498,386,873bytes, independently verified against upstream SHA256/Git object IDs, with manifest composite `2b2c862b0b0e4ce5b20441461eb35ed308ed4fbcc98fd85aa5cb98f24a348889`.

The isolated immutable runtime image is `sha256:f2bb9d558b40e4816cfcd9f21ff72fb2a0d25fdbebcc86c2aba227efc31a86bd`: qwen-tts0.1.1, Transformers4.57.3, Accelerate1.12.0, Torch2.10.0+cu130, SoundFile0.13.1. Native BF16/SDPA runs on reserved A100 GPU4, separate from text/research/image pools. No ML dependencies were installed in the shared API environment. FlashAttention is not used. The package's unused SoX utility emits a missing-binary warning; stock CustomVoice inference succeeds without that utility. This does not qualify untested utility features.

The private resident server binds localhost18104 and requires a0600 service-token file. It records immutable request hashes before inference, scopes recovery to workspaceID, and returns the same completed artifact on duplicate requests. A restart fails pending attempts rather than silently reinferring. The control-plane client sends one POST, reconciles unknown acknowledgements using the same attemptID, validates model/release/checkpoint/runtime pins, full-decodes bounded WAV output and publishes only after quarantine checks. Cancellations use model stopping criteria and are checked again before publication. API-wide durable inference intents remain the control-plane owner's responsibility.

Enabled fields: English language, stock Ryan/Aiden voice, seed, maximum duration1–60seconds, prompt1–1000characters. Output is mono24kHz PCM16WAV. Maximum duration is a generation cap, not an exact-length promise; generation may stop before all input is spoken. Over-duration, silent, corrupt or mismatched output fails validation and is not trimmed into a success. No reference audio, voice cloning, lyrics/style/emotion instructions or Bengali quality claims are supported.60credits reuses provisional local engineering pricing, not measured production economics. All difficulties share the same native model when ready, with a visible limitation.

Reproduce from the project root:

```sh
python3 services/workers/media/native/stage_speech.py
docker build -t tulshe-speech:qwen3-06b-011 -f services/workers/media/native/Dockerfile.speech .
.venv/bin/python infra/gpu/media-runtime-speech.py
.venv/bin/python -m unittest services.workers.media.native.test_native -q
```

The launcher expects GPU4 idle and the container name absent. It leaves the private worker resident. Configure the API/worker with `TULSHE_MEDIA_ENABLED=1`, `TULSHE_MEDIA_URL=http://127.0.0.1:18104`, and `TULSHE_MEDIA_TOKEN_FILE=/raid/arup/tulshe/.data/media-runtime.token`. Never print the token. Expose no private endpoints publicly.

`client.generate_speech(prompt,parameters,output_path,*,job_id,workspace_id,request_id=None,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False)` returns a validated artifact manifest. Accepted exact pins belong to the quote; the client never switches model/voice routes. Stock-voice readiness is advertised only after matching authenticated private health.

`evidence/gpu-smoke.json` records3/3 actual short outputs (Ryan7.28s, Aiden4.08s, bounded1.84s), source hashes and measured wall/memory values. `sample.wav` is actual native output, independently decoded with FFprobe as mono24kHz PCM16,7.280seconds,349,484bytes. No WER, native-speaker review,60second envelope, P95/yield, multilingual, training-rights or production quality qualification is inferred from three short clips. ACE-Step songs, MOSS effects and audiovisual targets require separate pinned adapters/evidence.

Primary references: [Qwen3-TTS source and usage](https://github.com/QwenLM/Qwen3-TTS), [exact official model](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice/tree/85e237c12c027371202489a0ec509ded67b5e4b5).

## Native songs, audiovisual clips, and effects

The additional cells use the same private durable protocol and shared GPU4 file lock. Only one heavy generation runs at a time. Source/card declarations, model access and actual inference are separate checks. All are `gpu-staging`, `qualified:false`, with provisional engineering prices reused from their task family.

| Capability | Exact checkpoint | Runtime/evidence |
|---|---|---|
| `song-acestep15` | `ACE-Step/Ace-Step1.5@19671f406d603126926c1b7e2adc169acbcade22`; selected6,336,688,236bytes, composite `70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106` | Native source `ca1e85fe9430179831e6bc6be790c332190a3866`, image `sha256:4b4a05a8e8fbaeb6c0d96c9003bd2dab32138990be658543508006043b6d2b01`;2/2actual10s instrumental/20s original-lyrics stereo48kHz WAVs,2.805/2.039s client time |
| `video-kandinsky6-lite` | `kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers@4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81`;26,670,723,308selectedbytes, composite `621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560` | Diffusers0.43.0/Transformers5.23.0, image `sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1`;1/1actual offload-v2 clip,106.69s client time,24,951,799,808bytes peak allocated |
| `effects-moss` | `OpenMOSS-Team/MOSS-SoundEffect@1cc77ff2357c8aa8f95fd0c6512cf3cf65860d6e`, composite `6d861b9bf42054deb199021c1e0aa0ffd9bfc933b4547173000af4fe37d65719`, plus `MOSS-Audio-Tokenizer@3cd226ba2947efa357ef453bcad111b6eafba782`, composite `158f27acf9e15743bd2384129b3a2462159e27d9fcac2e9a8f5a18148052972e` | Same5836d58image; exact local custom code verified before load;2/2bounded-v2effects produced3.920s mono24kHz PCM16 within4s caps,3.65/2.81s client time |

ACE uses the explicitly selected native Turbo DiT with its bundled text encoder and official VAE. The optional music LM is disabled and not downloaded. Its convenience precheck otherwise demands that unused LM; the adapter instead verifies all required component files/hashes, and uses a writable code overlay from the exact pinned source with immutable weight links. Blank lyrics means instrumental. Original lyrics/style are passed directly. Controls are10–60s,8steps,BPM,English and seed. Full60/120s yield, lyric ordering, pronunciation and native-speaker quality remain unqualified. Temporary upstream audio/sidecars are removed after transfer.

Kandinsky is the distinct fixed864×480 SD audiovisual preset,121frames at24fps and10PiFlowsteps. The model's5s temporal extent produces a5.042s encoded container; the quote advertises a5.1s maximum. Full PyAV decode and an independent complete FFmpeg decode checked H264/AAC, both tracks, dimensions,121frames and20ms AV drift. A sampled frame visually showed the requested stream/forest scene; this is not a quality benchmark. The earlier resident-v1 run took83.43s and peaked at49,144,446,976allocatedbytes. Model CPU offload approximately halved the allocated peak and produced the identical artifact hash. Those profiles have distinct releaseIDs. This does not qualify720p/1080p or the production video cost/SLO. The chosen Diffusers API exposes text/image AV but no native source-audio input; this initial route rejects all reference/master-audio conditioning and lip-sync claims.

MOSS requires its separately pinned7.10GB audio tokenizer, not an implicit mutable codec download. Both source and codec are public ungated Apache-2.0. Local custom processor initialization is invoked directly because AutoProcessor forwards unsupported convenience kwargs in this pinned source; offline environment settings are enforced before load. The first2v1inferences exceeded their4s caps and were rejected without publication. Bounded-v2 reserves2codec frames before generation, then validates the actual decoded sample count; it never trims an over-cap output. Both v2smokes passed; earlier failures remain separately visible. Current maximum duration2–10s is not an exact-length promise. No30s/semantic fidelity/load or Bengali quality claim is made.

Reproduce:

```sh
python3 infra/gpu/stage-approved.py acestep15
python3 infra/gpu/stage-approved.py kandinsky6-lite
python3 infra/gpu/stage-approved.py moss-effects
python3 infra/gpu/stage-approved.py moss-codec
docker build -t tulshe-media:acestep15-native -f services/workers/media/native/Dockerfile.acestep .
docker build -t tulshe-media:kandinsky6-d043 -f services/workers/media/native/Dockerfile.kandinsky .
.venv/bin/python infra/gpu/media-runtime.py music
.venv/bin/python infra/gpu/media-runtime.py video
.venv/bin/python infra/gpu/media-runtime.py effects
```

These commands expect their container names absent and reserved GPU4 capacity. The current persistent cells already run. URLs are localhost18105/18106/18107; explicit flags are `TULSHE_MUSIC_ENABLED`, `TULSHE_VIDEO_ENABLED`, `TULSHE_EFFECTS_ENABLED` and optional matching `_URL` overrides. All use `TULSHE_MEDIA_TOKEN_FILE`. `client_media.generate_song`, `generate_video`, `generate_effects` take the speech-style immutable pins; songs additionally accept `lyrics` and `style`. The control plane owns quote validation, tier/consent checks, durable global intent, lease fencing, publication and settlement.

Primary sources: [ACE native inference](https://github.com/ace-step/ACE-Step-1.5/blob/ca1e85fe9430179831e6bc6be790c332190a3866/docs/en/INFERENCE.md), [exact Kandinsky card](https://huggingface.co/kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers/tree/4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81), [exact MOSS card](https://huggingface.co/OpenMOSS-Team/MOSS-SoundEffect/tree/1cc77ff2357c8aa8f95fd0c6512cf3cf65860d6e).

## Private payload deletion

`client.purge_media(request_id,workspace_id,profile='speech'|'music'|'video'|'effects')` calls authenticated scoped DELETE `/v1/media/{id}`. The server removes payload/raw derivatives, retains the immutable attempt receipt and never resets an ID for reinference. A running purge records a permanent flag, requests cancellation and removes any late output again. Purging before a delayed submit creates a tombstone, preventing future dispatch. Image workers provide the same behavior via `image.client.purge_image`; pre-scope legacy image receipts require the original immutable quote proof. These hooks are consumed by the control plane's durable cleanup outbox. Backend retries call purge/status only. A missing/incorrect scope is not reported as successful deletion.

The native protocol CPU tests include lost acknowledgements, restart/replay, cross-workspace denial, malformed/corrupt/silent/over-cap outputs, unknown-ID tombstones and a deliberately non-cooperative late generator. Real GPU smoke is separate from those transport tests and from full workload qualification.
