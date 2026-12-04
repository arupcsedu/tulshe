# Bengali stock-voice engineering candidate

`speech-maya-bn` is a distinct, unavailable-by-default capability. Ordinary main
keeps it blocked: **Bengali stock voices await native-speaker review.** Existing
English speech keeps its own model, voice list and language. A successful WAV
decode is engineering evidence, not proof of Bengali intelligibility, naturalness,
pronunciation, vocal identity, safety or production readiness.

The isolated engineering path requires both `TULSHE_MAYA_BN_ENABLED=1` and
`TULSHE_MAYA_BN_ENGINEERING_CANARY=1`, an enabled owner-private runtime approval,
and the matching authenticated CPU-parent health. These flags are for an owned
staging API/worker only. Installing or starting a cell does not enable either
flag. Keep ordinary main disabled after any canary and retain `qualified=false`,
`human_reviewed=false`, `quality_qualified=false` in its evidence. Removing the
generation approval still permits a scoped DELETE of its original private job.

Only the two upstream named stock personas Ahana and Anirban are exposed, with
`language=bn`. The route accepts text of at most 256 characters / 1536 UTF-8 bytes,
an integer duration cap of 1–30 seconds and a bounded seed. It rejects uploads,
reference audio, embeddings, voice registration, cloning, style, lyrics, other
languages and other voices. The maximum duration can end before all text is
spoken; text-completion quality is explicitly unqualified.

## Immutable inputs

`services/workers/media/native/maya_assets.json` contains exact file lengths and
SHA-256 digests, including configs, tokenizer, stock-voice JSON, code and licenses.
No missing hash is replaced by an available placeholder. Stage verifies the exact
directory inventories and every byte without importing a model. Unknown files,
symlinks, pickle checkpoints, ECAPA assets and reference-voice assets are refused.

| Component | Exact pin | License |
| --- | --- | --- |
| Maya model | `maya-research/maya2-native` @ `87a83efdd6551e038246b6b37836a6264713eec3` | Apache-2.0 |
| Maya source | `MayaResearch/maya2-native` @ `c6b376868e268551d065c4206193e96257bef4a1` | Apache-2.0 |
| Mimi | `kyutai/mimi` @ `89091b3e466eb6a9d11e537bf26b144f194978f7` | CC-BY-4.0, attribution retained |
| Reviewed packages image | `sha256:38a8323e0ff493271cbbbe831a4a61e229a46ac261c42ae8c60f1a6d602b9898` | Upstream package licenses retained |
| System package manifest | `00245bcedaba0d5304a85d69bb966f1692ecfd0eaa21961367ec8cb3cc457009` | Frozen 142-package APT metadata |
| Installed wheel manifest | `e0d28ea7fd89898d863151dde4f5db83401531eb8d8d96451d54107182d6ea19` | Frozen metadata |

The packages image was built separately from official PyTorch Linux/amd64 base
`sha256:417bd75df6365104c283ea4c1651fb3530d9eb5a4c2fafa51943cff2a94e6385`.
Its actual frozen manifest contains Torch 2.8.0+cu128, Transformers 5.6.2 and
Triton 3.4.0; SpeechBrain is absent. The compiler derivative adds gcc 11.4.0 and libc6-dev through the official base distribution repositories. The initial Python-only layer lacked a C compiler: two original web attempts failed and were refunded. The installed Triton CPU extension-build path reproduced that failure, and a separate compiler-layer CPU build/load probe succeeded without Torch or models. This does not qualify native speech. `Dockerfile.maya-packages` documents the
initial Python dependency-layer recipe; `Dockerfile.maya-toolchain` retains the actual compiler derivative recipe from that exact original layer. A newly rebuilt dependency layer requires a new reviewed
actual manifest/image pin; the installer never downloads or rebuilds it.

## Build and stage explicitly

These commands are operator steps, not actions performed by tests or by the app.
Run from the project root as the existing non-root runtime owner, after the exact
local model, Mimi, source and reviewed packages image are already present.

1. Run `.venv/bin/python -m infra.gpu.maya context --output /absolute/new/private/context`.
   This creates only the closed `SOURCE_FILES` copy and returns its source digest.
   Use the actual repository package `__init__.py` files. Do not copy any test
   scaffolding or the entire workspace into the runtime build context.
2. Build the returned context offline with the legacy-compatible
   `services/workers/media/native/Dockerfile.maya`, `--network=none`,
   `--build-arg TULSHE_MAYA_SOURCE_DIGEST=<returned digest>` and the fixed wheel
   digest. The Dockerfile uses the reviewed packages image directly and runs no
   pip step. Record the actual resulting immutable runtime image ID.
3. Run `.venv/bin/python -m infra.gpu.maya plan`. It reads the current deployed
   controller records and performs no model or container mutation.
4. Run `.venv/bin/python -m infra.gpu.maya stage --runtime-image <actual image ID>
   --wheel-sha256 e0d28ea7fd89898d863151dde4f5db83401531eb8d8d96451d54107182d6ea19
   --model-root <exact snapshot directory> --mimi-root <exact snapshot directory>
   --code-root <exact reviewed source directory>`.

Stage creates only the missing **stopped** optional `speech-bengali` cell named
`tulshe-speech-maya-bn-gpu4`, on physical A100 **4**, internal port **18117**. It
requires the deployed two-A100 base and existing canonical video720 CPU-parent
template, read-only service token and decode broker. It creates no listener and
never starts, stops, renames, removes or upgrades a container. Its private create
intent permits reconciliation of the exact owned stopped cell after a lost
acknowledgment; unknown canonical names are never adopted. Publication preserves
all existing applied/layout records and updates their layout checksum under the
controller lock. Existing installed profiles are strictly attested and skipped.

The new configuration is `.data/maya-bn/runtime.json` with `enabled=false`; an
optional `TULSHE_MAYA_BN_RUNTIME_FILE` must name an absolute regular owner-private
file. All model/Mimi/code mounts are read-only, rootfs is read-only, user is the
existing non-root owner, capabilities are dropped, restart policy is disabled,
host memory/swap are each 64 GiB and the PID limit is 512. The existing internal
network and physical `/shared/gpu4.lock` fence remain authoritative. The source
closure includes the decoder client's `recipes.py` dependency.

## Required actual verification

CPU initialization checks the exact system-package manifest and a resolved executable regular gcc before reading model assets. No compiler or subprocess runs during ordinary health. The child repeats this preflight before importing Torch and pins CC to that resolved compiler. Triton copies host extensions from temporary build files into the declared bound TRITON_CACHE_DIR before dlopen, so the runtime /tmp noexec restriction is retained.

The CPU parent does not import Torch, initialize CUDA, load a model or expose the
upstream HTTP or voice-registration interfaces. Each accepted original job has
one durable dispatch intent and one disposable child. That child checks the
physical UUID, one visible logical device 0, A100 SM80, 8 GiB free guard and a
32 GiB Torch cap before model use. It constructs the pinned Engine with an
explicit safetensors index, a local tokenizer/backbone config and local Mimi;
no hub resolver, ECAPA, remote-code loader or `torch.load` fallback is permitted.

Native A100 kernel compatibility, cold memory, bounded latency and output remain
unverified until the operator runs an explicitly scoped engineering canary.
Record the actual source/runtime/wheel/model pins, hardware UUID, original quote
and job, single generation chain, peak Torch allocation, child PID/start epoch,
engine-thread shutdown, process reap, CUDA synchronization and full broker WAV
decode. A constructor failure or unknown teardown retains the durable device
poison; never forge a sync receipt, reset a GPU, retry an unknown job or evict a
foreign workload. Use only the existing reviewed controller for cold switching
and restore the prior canonical cells afterward. Native transport recovery is
GET-only after the one generation POST; uncertain admission is not replayed.

Quote, admission, artifact scanning, held-result release and final settlement
recheck the exact generation approval and runtime pins. Withdrawn approvals
cannot publish or charge a stale result. Private payload purge uses the original
job/workspace and fixed port even after generation is disabled. Temporal carries
the exact 900-second budget with no native inference retry. Stream reads and
both broker decodes share remaining bounds rather than extending the deadline.

The offline tests use synthetic transport/container metadata and inert model
classes. They verify refusal, source closure, custody, controls and budgeting;
they perform no network, Docker, CUDA, native synthesis or human review.

Human acceptance requires actual independent Bengali native speakers to listen
to retained original-text artifacts, record intelligibility, pronunciation,
naturalness, omissions/repetitions and undesirable artifacts, and sign the
scoped listening assessment through the existing authority workflow. Obtain
those observations without inventing a registry, credentials, human scores or a
production release. Named stock voices are synthetic personas; they do not
authorize a performer identity or voice clone.
