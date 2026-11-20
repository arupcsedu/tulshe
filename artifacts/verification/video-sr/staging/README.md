# Pinned public SR checkpoint staging

The three public MIT model tensors were downloaded anonymously from the exact
upstream revision and verified against their LFS SHA-256 and size. Six previously
captured UTF-8 model-card/configuration bodies were reconstructed only after
their recorded SHA-256 matched. No Torch, model load, inference or GPU operation
was used by the staging controller.

- Model: `kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers`
- Revision: `3d6672923a4dfcd387961864654e123dd53b8ee4`
- Checkpoint composite: `b0832608205fd60fd7bda7811cc5a4aae47c83c262fcfb3114fe091a073c11c4`
- Three tensor bodies: 17,451,303,820 bytes; nine pinned files: 17,451,315,913 bytes.
- Elapsed: 156.248 seconds; zero retries, within the 18 GiB / 20-minute bounds.
- Snapshot manifest SHA-256: `dea2dd7bf2889b39b7bb1461de48218451d97dc38c710c2c84c4031a59c1de8e`.

The complete snapshot was atomically renamed to
`/raid/arup/.cache/tulshe-models/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers/3d6672923a4dfcd387961864654e123dd53b8ee4`.
Its model-card license notice is retained in `README.md` and the manifest. Tensor
and configuration files are read only. `receipt.json` contains all pins, sizes,
timings and final manifest checks; model bytes are outside Git.

`download.py` defaults to a plan with zero network calls. `--run` is a one-shot
download command, guarded by a persistent admission marker and refusal to replace
an existing target or retained partial. It is not a revalidation command and must
not be replayed to check retained evidence. A default-plan project-root indexing
error occurred before admission and is recorded separately from the successful
download. Model compatibility, GPU feasibility and product quality are separate
qualification steps.
