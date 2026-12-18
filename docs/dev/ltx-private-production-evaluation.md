# Private LTX adapter and production comparison

`services/model_lab/production.py` adds operator-only adapter approval,
content-addressed resolution and paired production command preparation. It has
no HTTP routes or GPU admission. The curriculum remains closed to production
training/serving until the separate native and evaluation qualifications pass.

An operator calls `approve_private_adapter` with the actual training directory,
native intent/receipt, workspace/campaign, dataset/config digests and approved
production image. It checks the real safetensors header and bytes, the matching
adapter manifest/result, exact base components, the completed native receipt and
CUDA drain/restoration. Files are copied into a private workspace/campaign-scoped
content-addressed store. Approval is for private evaluation and grants no release.
`resolve_private_adapter` rechecks the stored manifest, source binding and live
adapter bytes each time; an ordinary request never supplies an adapter path.

`build_pair` verifies the base snapshot and clean pinned upstream source, freezes
prompt/reference hashes, and prepares matched base/candidate commands using the
existing `story_ltx_binding`. The candidate adds only `--lora APPROVED_PATH 1.0`.
Both retain 30 first-stage steps, the pinned distilled second-stage adapter,
BF16, temporal carry, exact-duration MP4 and identical native/output geometry.
The binding's inherited `generate` method retains its sandboxed decoding,
crop/encoding and final-output checks; the caller still owns admission, device
locking, cancellation and durable result publication.

At the [pinned upstream entrypoint](https://github.com/Lightricks/LTX-2/blob/f0f2f8607189c78a72420b2b63cb1975b5eca179/packages/ltx-pipelines/src/ltx_pipelines/ti2vid_two_stages.py),
additional LoRAs enter both stages. The current application does not pass
`--refine-audio`: stage 2 refines video and preserves stage-1 audio. Enabling
second-stage audio refinement would require a distinct, separately compared
profile rather than silently changing this baseline.

`validate_completed_pair` requires credential-free browser captures, actual
canonical server job lookup, matching execution/command/settings/input receipts,
live output hashes and complete sandboxed H264/AAC MP4 validation. The prospective
private browser endpoint is **not implemented or admitted** by this module.
Even a completed pair remains unqualified for perceptual quality or release.
Tests use explicitly synthetic native/browser records and do not establish CUDA,
browser, adapter-serving or video-quality qualification.

Verify CPU controls:

```bash
python -m pytest -q services/model_lab/test_production.py
```
