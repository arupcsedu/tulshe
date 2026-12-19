# Native engineering queue on GPU 0, 2026-12-19

The user-authorized unfinished native engineering queue now targets physical
**A100 0**. The former GPU4 coordinator stopped without admitting a native case.
`research64k-bf16` remains stopped with its exact configuration preserved and its
capability explicitly paused until the user requests resume. GPU4's foreign
Lantern workloads, original Story fault and pending restoration are untouched.

The published, frozen execution source is
[`5c00607`](https://github.com/arupcsedu/tulshe/tree/5c00607d94f936de5ac6ce5afe6601fdbf1eafb1),
on `feature/ltx-native-gpu0-startup-20261219`. The main application source is
unchanged. The operator worker executes from that separate checkout, rechecks
387 pinned source files before admission, and binds every native intent,
configuration, container request, physical UUID, mutex and result to GPU0.
Rebuilding its native image requires the existing pinned base image and locally
licensed LTX weights; weights, training clips, checkpoints and credentials are
excluded from Git.

The first GPU0 attempt exited with no training result or completion receipt. An
isolated container reproduced a startup mismatch: NVIDIA's runtime changed its
in-process selector to `void` after Docker selected GPU0. The corrected parent
and child accept that exact runtime value while host container attestation still
requires the selected physical index. Before model work, the CUDA child must
verify one visible A100 with the exact GPU0 UUID and inherit the selected mutex.
Early parent failures now preserve bounded diagnostics.

The failed original operation remains immutable and is never replayed. A separate
cold reconciliation verified its stopped identity and timestamps, acquired
controller/admission/device locks, checked the research pause and cold peers,
and repeatedly verified current physical drain. Its durable receipt preceded
removal of the exact owned admission marker. It establishes present drain and
does **not** manufacture the missing original CUDA synchronization receipt.
Two failed operator comparison checks were preserved; one compared unordered
Docker mounts as ordered, and another compared an abbreviated audit state to
the full Docker state. Both failed before clearing the original fault; the
corrected comparisons passed before recovery completed.

Verification passed **609 host tests with 18 dependency skips**, plus **103
training-core/comparator tests with zero skips** in the native PyTorch image.
The latter used no GPU requests, network, weights or dataset mounts. A separate
actual NVIDIA-container startup regression passed with the consumed `void`
selector, without importing Torch. These checks are prerequisites, not native
training or model-quality claims. Live preflight returned GPU0 `ready`.

The first actual GPU0 S02/rank8 run **completed four updates**, with finite,
nonzero gradients and adapter delta L2 `0.1583073651`. Its executor took
`24.3949` seconds, including `3.2095` seconds of training, and reported peak
allocated VRAM of `38,497,799,168` bytes (about **35.9 GiB**). Host preparation is
additional time. The actual container requested only GPU0; child, container and
host receipts bound its exact UUID and verified synchronization, reaping and
physical drain before the next admission.

The complete S02/rank8 sequence then passed: fresh four updates, deliberate
interruption after a flushed two-update checkpoint, and two resumed updates.
All **15 exact CPU comparison checks** passed, including final weights,
optimizer, CPU/CUDA RNG state, losses, gradients, cache maps and midpoint state.
The final adapter file hashes also matched. This is **three verified operations,
eight actual new updates**, including one expected failed interruption and two
completed native runs. The queue advanced to S09/adapter dropout. The comparison
qualifies only this declared cooperative interruption case; it supplies no
crash/power-loss recovery, main-app activation, model-quality improvement or
release evidence.

The corrected queue uses fresh directories and preserves the original eight-hour
deadline, **2026-12-20 00:45:43 UTC**. It plans five fresh/interrupted/resumed
profiles and thirteen resource cases: **28 newly registered native attempts and
66 planned new updates**, including the completed first run, with five expected
midpoint failures and exact CPU state comparisons.
The prior failed native start makes the cumulative attempt ceiling **29**.
Ninety seconds and both retained prior GPU0 directories count toward the original
three-hour/24-GiB resume allowance. Prior coordinator evidence also counts under
the unchanged resource allowance. An unexpected failure stops new admissions
without automatic retry; a host timeout never signals the original CUDA child.

The mutable private coordinator status is
`.data/ltx-qualification-20261219/automatic-gpu0-run-v2/status.json`.
Its `STOP` file stops future admissions while active native custody finishes.
The execution plan is `gpu0-execution-plan-v4.json`, SHA
`7943de23617f25ac9781434d3767032e01810074b3d33340c484e8d44f7ab360`.
All earlier plans and failed namespaces are retained as historical evidence.

The queue does not complete T0–T9, qualify a camera metric, seal a powered cohort,
supply human reviews, activate main-app full-state resume or authorize a release.
Those gates remain open and later datasets remain locked. Current native
results are recorded in the accompanying
[verification artifact](../../artifacts/verification/ltx-gpu0-migration-20261219/verification.json).
