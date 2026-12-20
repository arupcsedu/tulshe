# Explicit GPU0 private LTX serving

The legacy private profile defaults to physical GPU4. An explicit GPU0 profile
uses `private-ltx-eval-gpu0`, port18129, `/shared/gpu0.lock`, a separate private
registry/client namespace and the physical UUID in its signed runtime context.
Ordinary public Story video continues to use its existing GPU4 profile.

GPU0 admission requires every owned GPU0 peer to be cold. It cannot evict a
resident text/research/image profile. Controller admission, canonical job/action
ownership, foreign allocations, physical drain, memory and actual container
placement remain checked. The research pause is operator-owned and is not
removed by private evaluation. An uncertain original operation is status-only.

The exact three-key legacy runtime identifies GPU4. A new runtime must supply
all five fields: `runtime_image_digest`, `executor_digest`, `source_digest`,
`physical_device` and `gpu_uuid`. Partial overrides, other cards and boolean
device numbers are rejected. A GPU0 completed pair also requires matching
physical-device/UUID fields in the trusted canonical parent and child receipts.
No browser request can provide a native runtime or artifact path.

The unchanged pinned base has48 transformer blocks. A trained manifest may
declare ranks4,8,16 and the existing outer-q/v, outer-q/k/v/out or all-block
q/k/v/out recipes. These correspond to16,32,384 exact targets. Each factor is
matched against the real base tensor shape, upstream key mapping and approved
adapter hash. Headers without a manifest retain the closed S00/rank4 policy.
Actual fuser hooks require every expected factor to be finite and byte-exact,
and every target to be applied in both generation stages. Unsupported ranks,
additional targets, incomplete pairs, gaps/overlaps and dropped factors fail.

Build and stage only from a frozen source checkout, using fresh operator paths:

```bash
python -B -m infra.gpu.private_ltx_evaluation build --area /absolute/new/build
python -B -m infra.gpu.private_ltx_evaluation plan --device 0 \
  --deployment-root /absolute/deployment --weights /absolute/licensed/weights \
  --image-record /absolute/new/build/image.json \
  --adapter-store /absolute/private/registry --gpu-uuid GPU-...
# The corresponding stage command creates one STOPPED cell; it does not render.
```

The package includes CPU structural controls for all declared ranks/scopes,
actual upstream two-stage expanded-fusion controls, device/UUID substitution
controls, signed canonical pair checks and no-eviction installer tests. Actual
GPU serving qualification is recipe/image/profile-specific and must retain its
native MP4 and custody receipts. Structural support does not qualify every
combination or establish improved video quality, a scientific technique result,
distribution rights or a release.

Scientific dispatch additionally uses a signed, versioned `campaign_scope` with
the canonical run, training attempt, pair, comparison and sample IDs, the frozen
matrix digest, seed and control kind. It accepts only the corresponding bounded
generation seed and requires `base-only` to use the baseline variant. A baseline
control may retain a real approved engineering adapter solely as its access
handle; it must never apply that LoRA or claim candidate training. Baseline-only
pair preparation emits no candidate command or output. The ordinary private
pilot remains fixed to seed42. HTTP clients cannot supply a scientific scope;
the trusted coordinator must bind it to current canonical matrix/rights/cohort
and review records before signing a native request. Scope transport does not
grant scientific admission or qualification.
