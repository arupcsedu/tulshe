# WAN2.2 prompt-video story binding

`story_wan.NativeWANStoryBinding` is separate from the historical WAN S2V
adapter. The new release uses the real `WanTI2V` text/image path; a missing image
selects native text-to-video. It requires no fabricated reference or silence WAV.
Optional master audio is composition only and never drives this model.

## Exact inputs and runtime

- Model: `Wan-AI/Wan2.2-TI2V-5B`, public Apache-2.0 revision
  `921dbaf3f1674a56f47e83fb80a34bac8a8f203e`.
- Model authority: [story_wan_manifest.json](story_wan_manifest.json), 12 files,
  34,201,521,212 bytes; checkpoint SHA256
  `7532035cdff6427ac058cfa185fdc00ddb7191bfa684c2b2199f9ba53160e6a7`.
- Upstream source: `Wan-Video/Wan2.2` revision
  `1ea34ff48f87168174e12956e200b1d908b1c5ff`, with its clean Git metadata.
- Existing package base: immutable image config ID
  `sha256:811797587d5dba4bf5570019f3ea0a89a6f1bfb2b770c4462ee2fe72486012ff`.
  It contains CPython 3.12, Torch 2.10.0+cu130, Transformers 4.51.3,
  NumPy 1.26.4, Diffusers 0.35.1 and FlashAttention 2.8.3.
- Native Python: `/opt/wan/bin/python`; source: `/opt/wan-src`; app: `/app`.
- Assign only physical A100 4, namespace CUDA 0. Keep the parent service's
  `/shared/gpu4.lock`, `gpu-media` pool and exact controller device attestation.

Use a new source-only image layer over the immutable package base; copy the
current `services/` source to `/app/services`, preserve its existing upstream
checkout and package environment, and normalize only public code permissions.
No new Python packages, model files or credentials belong in that image layer.
The common story server/controller supplies its entrypoint, source digest,
runtime identity, private token and stopped-cell installation record. Do not
reuse the older S2V runtime's identity or readiness evidence for this release.

The worker requires `TULSHE_GPU_PROFILE=two-a100`,
`TULSHE_STORY_PHYSICAL_DEVICE=4`, `CUDA_VISIBLE_DEVICES=0`,
`TULSHE_STORY_RESOURCE_POOL_ID=gpu-media`,
`TULSHE_MEDIA_GPU_LOCK=/shared/gpu4.lock`, `HF_HUB_OFFLINE=1` and
`TRANSFORMERS_OFFLINE=1`. `NVIDIA_VISIBLE_DEVICES` accepts only `4` or the
controller-attested CDI normalization `void`; the worker also checks exactly
one CUDA-visible A100 SM80. No Hugging Face token is mounted or read.

## Frame and composition contract

Accepted duration is 1–30 whole seconds at 1280×704, 24 fps, 50 inference steps,
BF16, CPU offload and batch one. The shared source-bound scene plan supplies up
to six genuine shots of at most five seconds each. The first shot uses text or
the selected user image; subsequent shots use the preceding generated final
frame as native I2V conditioning. This carries visual context without claiming
an unbroken latent trajectory or seamless shot transitions.

Each shot requests `seconds × 24 + 1` native frames to satisfy the `4n+1` grid.
Only the extra terminal grid frame is removed. Retained frames are encoded to
H.264 at their original 24 fps with CRF20, maximum 3.5 Mbit/s and one-second VBV;
segments are concatenated without loops, frame interpolation or synthesized
duration padding. The complete result contains exactly `duration × 24` frames.
This shot composition is distinct from a single native 30-second forward pass.

Without an audio master, the MP4 has a video stream and no audio stream. When
a complete authorized PCM16 master excerpt is selected, FFmpeg muxes that
excerpt as AAC at 192 kbit/s with an explicit output duration. No `-shortest`
rule may cut reordered video frames. The original WAV remains immutable;
AAC output is not byte-identical source audio.

## Binding boundary and verification

The parent owns source authorization and original hashes, physical exclusion,
durable single-dispatch receipts, cancellation recovery, final isolated decode,
publication and private-payload purge. The binding verifies the full checkpoint
and clean source, then writes one owner-private 0600 request file for a single
native subprocess. Prompts never enter subprocess argv, stdout or ordinary
stderr. Only bounded exception-class/code-location diagnostics are retained.
The subprocess reuses one pipeline for its shots and drains CUDA on exit.

CPU checks:

```bash
.venv/bin/python -B -m pytest -q services/workers/media/native/test_story_wan.py
```

These checks do not qualify model output or speed. The source-layer image must
pass its own offline package/source/weight gate, followed by actual main-web
prompt-only, optional-source and multi-shot duration generation on physical 4,
complete frame/audio decode, browser playback/download integrity, accounting
and purge checks. Representative quality, continuity and performance require
separate evidence; a 30-second control or concatenated file alone proves none.
