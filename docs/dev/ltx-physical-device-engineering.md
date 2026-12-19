# LTX engineering runs on physical GPU 0 or 4

The bounded campaign core accepts exactly the integer physical device `0` or
`4`. This selects a host GPU; inside its single-GPU child namespace the visible
CUDA ordinal remains `0`. It does not grant dispatch authority or change the
original GPU 4 S07 recovery protocol.

`campaign.freeze_run(..., physical_device=4)` defaults to the existing GPU 4
contract. Its omitted and explicit `4` forms produce the same serialized config
bytes, config digest, recipe digest and matrix digest as before this change.
`physical_device=0` changes only the existing physical-device field and config
digest. Revalidate the result with `campaign.validate_run(config, records)`;
booleans, floats, strings and other device numbers are rejected.

`campaign_engine.run(..., physical_uuid=uuid, physical_device=4)` also defaults
to GPU 4. A caller dispatching GPU 0 must explicitly pass `physical_device=0`
and the host-attested GPU 0 UUID. The host device must match the frozen config
before Torch or model loading. The child must expose exactly one A100 with the
matching actual UUID. A completed result records the passed, validated host
device and UUID, plus the observed namespace UUID. The namespace UUID check
does not independently discover host ordinals: the dispatch/custody layer must
attest the host device-to-UUID mapping.

The existing interrupted-resume plan schema is unchanged. Its strict integer
`device` must agree with every profile config, operation intent, completed
receipt and training result. Every arm retains its plan-bound UUID and source
pins. Comparison output reports that selected physical device. Config hashes
remain checkpoint bindings, so a GPU 4 checkpoint cannot become a GPU 0 resume
source by changing only a plan label.

A GPU 0 queue therefore requires fresh configs, operation namespaces, exact
source/image pins and the appropriate host admission proof. Previous GPU 4
results are historical evidence and are not native qualification for GPU 0.
Neither this support nor the CPU tests qualifies training quality, full campaign
execution, main-application resume, human review or release.

CPU checks:

```bash
python -B -m pytest -q -p no:cacheprovider ml/ltx_lab/test_campaign.py infra/gpu/test_ltx_resume_compare.py
```

The namespace admission controls use injected CPU-only CUDA descriptors and stop
before model/cache/media work. The actual tensor continuation controls require
CPU Torch and safetensors; the standalone comparator suite can also run with
`python -B -m unittest infra.gpu.test_ltx_resume_compare` in an approved CPU-only
environment. Skipped tensor dependencies are not native verification.
