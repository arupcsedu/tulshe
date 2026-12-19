# Physical device selection for LTX engineering probes

`infra.gpu.ltx_campaign_probe run --device 0|4` selects one physical A100.
Omitting `--device` preserves physical GPU4. The legacy default UUID belongs to
GPU4; GPU0 therefore requires an explicit `--gpu-uuid` matching GPU0's actual
physical UUID. A missing, malformed or other card's UUID cannot grant admission.
No card other than 0 or 4 is accepted, including through an internal Python call.

This changes only the operator engineering probe. A new source-pinned native
image and new frozen device-specific configurations are required. Existing GPU4
intents, image records and interrupted checkpoints remain immutable. A GPU4
checkpoint cannot resume under a GPU0 configuration because physical device is
part of the configuration digest. The original failed S07 and its recovery
authority remain bound to GPU4; this option cannot migrate or replay that work.

For the GPU0 idle-held workflow, every owned GPU0 profile must already be stopped.
The probe refuses a running owned GPU0 profile before writing a custody journal
or sending a stop. Its prior profile and prior record remain `null`; after the
native child drains, it starts no profile and leaves GPU0 cold. The scheduler is
responsible for maintaining and independently checking the approved route pause
and idle-hold plan before every admission. A cold service is not sufficient proof
that the route is paused. GPU4 retains its existing exact prior-profile
attestation, bounded eviction and restoration behavior.

Physical PID ownership is checked twice on the selected card before preparation.
Only the exact attested GPU4 prior container's host PIDs can be allowed. With no
prior profile, any physical CUDA context blocks the probe. Foreign Docker and
non-Docker workers are never stopped; missing local `/proc` entries do not imply
an empty card. Strict physical drain and fault checks still precede memory checks
and native admission.

The intent, controller maintenance/fence, container device request, visible GPU
environment, shared-state mount, inherited mutex, child engine argument and
actual result all bind the same physical device and UUID. The created stopped
container is inspected before start, rejecting another card, multiple/all cards,
extra device nodes, mismatched environment or an incorrect shared mount. The
container's logical CUDA index remains `0` because only one physical card is
visible. Source and input-scope checks remain required.

The host's inspected Docker configuration must retain the exact selected index.
Inside a running process, NVIDIA's CDI device injection can consume that selector
and rewrite `NVIDIA_VISIBLE_DEVICES` to exactly `void`. Only this known runtime
value is additionally accepted by the CPU parent and child binding check; empty,
`all`, another card and other selectors remain rejected. The inherited lock,
logical CUDA index and declared UUID still match, and the child must verify one
visible A100 with the exact physical UUID before model/cache work. A host Docker
configuration declaring `void` is rejected. Parent failures retain a bounded,
sanitized `parent-diagnostic.json` alongside the unchanged original custody.

Example operator arguments appended to a separately reviewed complete command:

```bash
--device 0 --gpu-uuid GPU0_UUID_FROM_TRUSTED_PHYSICAL_INVENTORY
```

Do not substitute a GPU4 UUID, edit an old intent or reuse an existing operation
directory. Uncertain native work keeps its existing custody and is status-only.
Device selection does not qualify interrupted resume, complete T0–T9, supply
human reviews, qualify camera metrics, freeze cohorts or authorize a release.

CPU-only verification:

```bash
.venv/bin/python -m pytest -q \
  infra/gpu/test_ltx_probe_devices.py \
  infra/gpu/test_ltx_campaign_probe.py \
  infra/gpu/test_ltx_probe_context_guard.py \
  infra/gpu/test_ltx_probe_checkpoint_stop.py \
  infra/gpu/test_ltx_probe_inputs.py
```

The tests use fake physical inventories, fake controller/container boundaries and
opaque checkpoint fixtures. Actual native GPU0 qualification requires separate
completed updates and checked device-specific receipts under the rebuilt image.
