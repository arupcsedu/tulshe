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
