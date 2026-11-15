# Native image worker

This module contains genuine pinned `Flux2KleinPipeline` and compatible `ZImagePipeline` adapters. CPU PNG helpers are explicitly unit fixtures; the app's real model route never substitutes them.

```sh
python3 -m services.workers.image.download --model flux-klein \
  --destination /raid/arup/.cache/tulshe-models/FLUX.2-klein-4B/e7b7dc27f91deacad38e78976d1f2b499d76a294
docker build -f services/workers/image/Dockerfile -t tulshe-image:flux-klein-diffusers037 .
.venv/bin/python -m unittest services.workers.image.test_image services.api.test_image_routing -v
.venv/bin/python -m services.workers.image.stage --gpu 1
```

The staging command requires the specifically reserved idle GPU1, starts a resident worker bound to `127.0.0.1:18101`, verifies the snapshot, generates three approved synthetic-prompt images at512/768/1024 and leaves the worker running. Stop the named `tulshe-image-gpu1` container before a fresh cold start; never remove another worker's reservation. It creates an ignored mode0600 service identity file at `.data/image-runtime.token`; do not print or commit it. The API and dispatcher use:

```sh
export TULSHE_IMAGE_ENABLED=1
export TULSHE_IMAGE_URL=http://127.0.0.1:18101
export TULSHE_IMAGE_TOKEN_FILE=/raid/arup/tulshe/.data/image-runtime.token
```

`client.generate_image(prompt, parameters, output_path, *, capability_id, request_id, job_id, workspace_id, model_id, release_id, checkpoint_digest, runtime_image_digest, cancelled)` returns validated image metadata and writes the PNG only after independent transfer validation. It never sends browser/user tokens or arbitrary URLs. Private service requests are authenticated; exact model pins, strict schemas and a one-generation lock are enforced. A stable request ID is persisted before inference, duplicate identical input returns its original state/result, changed input conflicts, and a transport ambiguity queries the original ID without another submit. Cancellation is checked during steps and before publication. The output manifest records real model/runtime/checkpoint, dimensions, MIME, checksums, seed, steps and GPU timing; synthetic is false for actual native inference.

`registry.py` publishes the real model only when explicitly enabled and the private worker is ready. Compatible Z-Image remains unavailable without its own weights/smoke. References, editing, extra images, arbitrary negative-prompt/strength options and unsupported step counts remain unavailable. The20-credit image SKU is a provisional local/staging engineering value, not approved production pricing. The small smoke does not establish production quality, safety or capacity.

Primary references: [official FLUX.2 Klein4B model/license](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), [Diffusers0.37 FLUX2 API](https://huggingface.co/docs/diffusers/v0.37.0/en/api/pipelines/flux2), [official Z-Image-Turbo model](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo), [Diffusers Z-Image API](https://huggingface.co/docs/diffusers/v0.37.0/en/api/pipelines/z_image).
