# Set up prompt-first LTX2.5 and Wan2.2 video

The ordinary Videos composer offers two native profiles with optional source
material and a horizontal duration slider, −/+ buttons and an editable
**Duration (seconds)** field. Choose a model or Auto, describe the subject and
action (or an explicitly still scene), choose 1–30 whole seconds, optionally
select reference material, and click **Create** to prepare a scene proposal.
New WAN/LTX creation follows [research-grounded video planning](video-grounded-planning-20261212.md): context resolution, approved-source
evidence for factual requests, visual planning and a bounded critic. Creative
requests make no research HTTP calls. Review or edit the proposal, then use
**Approve and create** explicitly before video preparation, quoting or
generation. An edited proposal receives one additional bounded critic check.
A cold video model loads automatically after approval; videos have no separate
**Prepare model** step. The earlier [cue guard and duration tests](video-prompt-guard-20261212.md)
retain their original historical scope.

Planning uses the ordinary pinned local 9B text service on physical **A100 0**.
It is capped at **six text passes/120 planning credits**, including at most one
repair and one edited-prompt critic. The video has a separate **225-credit**
maximum on physical **A100 4**. Completed planning passes can be charged when a
critic blocks the proposal and no video starts. The current maximum for one
fully admitted planning/video request is therefore 345 test credits. Planning
is not an uncharged video preparation operation.

The final [ordinary-web planning canary](video-grounded-planning-20261212.md)
completed four text passes on GPU0 (80 credits), an explicitly edited approval,
and one 1-second silent WAN generation on GPU4 (225 credits). Playback, exact
download hash, strict full decode and original-row/accounting preservation
passed. The seven earlier rejected plans/400 credits remain recorded, with
55,040 credits available and none held after all 705 credits reconcile. This
wave does not repeat the earlier LTX or 30-second native matrix. Native V4
source/image identities below are preserved; no video image rebuild occurred.

This guide covers installation and rebuild procedure. The [V3 native/browser
matrix](video-prompt-duration-20261212.md) completed five video cases, including
both 30-second outputs, sources and Auto. The [V4 scene-coverage follow-up](video-scene-coverage-20261212.md) activates the grouped-scene correction and
verifies two fresh one-second native canaries; it does not repeat a 30-second
forward run. CPU imports and prepared health alone remain setup checks.
Independent quality, lip-sync, continuity, representative load and operating
costs require their own evaluation; these releases remain `qualified:false`.

## Supported behavior

| Setting | LTX2.5 | Wan2.2 |
| --- | --- | --- |
| Capability / preparation profile | `video-ltx25` / `ltx25-story-v1` | `video-wan22` / `wan22-ti2v-story-v1` |
| Native target / controller key | `ltx25-story` / `story-ltx` | `wan22-ti2v` / `story-wan` |
| Release | `ltx25-prompt-30s-49b093a3-v1` | `wan22-ti2v-prompt-30s-921dbaf3-v1` |
| Geometry / frame rate | 768 × 512 / 24 fps | 1280 × 704 / 24 fps |
| Accepted duration / final frame count | Integers 1–30 seconds; default 5; exactly `24 × seconds` frames | Same |
| Native steps / execution | 30 stage-one steps; BF16, CPU offload, batch 1 | 50 steps; BF16, CPU offload, batch 1 |
| Prompt only | Native text-to-video with generated audio | Native text-to-video; output has no audio stream |
| Optional PNG/JPEG | Native image conditioning | Native image conditioning |
| Optional master WAV | Audio conditions generation | Selected excerpt is added during final composition; audio does not condition Wan |
| Longer duration | Native temporal windows carry video/audio latents; original prompt retained | Newly generated shots of at most five seconds, composed with preceding final-frame image conditioning |
| Physical GPU / logical CUDA / pool | A100 4 / CUDA 0 / `gpu-media` | Same |
| Native service port | `18122` | `18121` |
| Maximum execution time | 10,800 seconds per accepted attempt | Same |
| Engineering video price | Flat 225 credits for an accepted 1–30-second video job; bounded planning is charged separately | Same |

The final file is H.264 MP4 with AAC when an audio stream is present. Wan's
multi-shot composition does not establish a single uninterrupted 30-second
forward pass or seamless transitions. The output is bounded to 20 MiB.
Execution ceilings and queued GPU-time estimates are planning bounds; test
credits are not verified fiat operating costs.

An optional source must be an authorized, ready, unexpired asset in the selected
workspace and project. Images must decode as one static PNG/JPEG with each side
32–2048 pixels. Masters must be PCM16 WAV, 24/44.1/48 kHz, mono/stereo, at most
120 seconds. Each source has a 20 MiB file limit. The chosen master offset must
leave the complete selected video duration available. A 30-second video therefore
needs a complete 30-second excerpt. Originals remain unchanged; AAC output is
not a lossless copy of the WAV.

Both sources may be empty for these profiles. Their source controls do not
require performer-consent fields for an imagined scene. The historical
`video-wan22-performer` release retains its separate required-source and consent
policy. Historical five-second releases remain addressable for accepted jobs
and input history; the configured ordinary composer shows the new two profiles.

Auto follows the published task, difficulty and readiness policy. With both
profiles ready, Simple/Standard prefer Wan and Advanced prefers LTX. A ready
compatible alternative can precede a cold preferred model. Explicit selection
keeps the selected model. Source, duration, draft or displayed model/credit-term
changes invalidate an automatic continuation. Reload resumes the original
preparation receipt and requires another Create before generation; Retry creation
recovers the original uncertain request rather than creating another charge.

The semantic context/planner/critic passes occur before approval and use the
bounded text budget above. After approval, the native timeline compiler still
records a source-bound timeline with zero additional model calls. Explicit
`Scene:`/`Shot:` lines retain source order, while shared style, camera and
negative instructions accompany each Wan shot. Neither source capture nor
planning establishes semantic rendering or perceptual fidelity. See
[source access, attribution and retention](video-grounding-sources.md) for the
bounded primary collection, encyclopedia access limitations and seven-day
source-excerpt expiry. Planning drafts expire after 30 minutes; stale or
changed drafts require a new proposal. Accepted job recovery preserves its
original quote and admission key.

## Restore the application and exact external assets

Use the nonroot deployment owner on Linux amd64. Establish the base application,
private main database/settings, existing two-A100 controller and isolated decode
broker before adding these cells. The approved physical devices are **0 and 4**;
GPU4 is shared exclusively between cold media profiles. GPU0 remains available
for its independently admitted workload. Follow [GPU rebuild prerequisites](GPU_REBUILD.md)
for transferring exact image config IDs and layers, and
[cold model preparation](cold-model-preparation.md) for the main operator scope.

Git contains code, manifests, package locks and setup instructions. Licensed
weights, credentials, private datasets, tokens, database contents and image
archives are external assets. Another host must restore the following exact
package/source base images or separately implement and qualify their complete
source rebuild. A similarly named Docker tag does not establish the required
image config identity, and the historical image archive need not contain these
newer bases.

| Capability | Required local package/source base tag | Exact image config ID |
| --- | --- | --- |
| `video-ltx25` | `tulshe-conditioned:ltx25-audio-native-v1` | `sha256:9cd4f8e6b28cf34fcdfb86b0717ae2335ad057654483fac60d5fb6c9673be906` |
| `video-wan22` | `tulshe-conditioned:wan22-s2v-native-v1` | `sha256:811797587d5dba4bf5570019f3ea0a89a6f1bfb2b770c4462ee2fe72486012ff` |

The [earlier LTX setup guide](ltx25-local-setup.md) documents its six BF16
components and base package/source assembly. Use this guide for the current
video UI and prompt-first releases. The [Wan binding guide](../../services/workers/media/native/README.story-wan.md)
records its pinned package versions and native composition contract. Both new
images preserve their existing clean upstream checkout and Python environment;
their source-layer builder installs no additional packages.

| Model authority | Exact revision | Files / bytes | Checkpoint digest |
| --- | --- | --- | --- |
| `Lightricks/LTX-2.5` | `49b093a39c19169a8a81721dcc541e07e945232f` | 6 / 80,014,806,972 | `81a7ebaa2d8ad4c09b8dd705fa82e65252591ddd931414a79efba471b1c486b4` |
| `Wan-AI/Wan2.2-TI2V-5B` | `921dbaf3f1674a56f47e83fb80a34bac8a8f203e` | 12 / 34,201,521,212 | `7532035cdff6427ac058cfa185fdc00ddb7191bfa684c2b2199f9ba53160e6a7` |

LTX requires approved model access and the applicable accepted license or
commercial agreement. Keep that record with the deployment owner. The public
Wan snapshot uses its recorded Apache-2.0 terms. Obtain exact files with an
approved host download tool and credential profile, outside the application
environment. Runtime images and inference containers receive no Hugging Face
credential. Their model resolvers are offline.

The authoritative per-file paths, sizes and SHA256 values are returned by
`story_video_spec.manifest(capability_id)` and tracked in
[the LTX profile](../../services/workers/media/native/conditioned_ltx_profile.py)
and [the Wan manifest](../../services/workers/media/native/story_wan_manifest.json).
The clean upstream source commits are respectively
`Lightricks/LTX-2@f0f2f8607189c78a72420b2b63cb1975b5eca179` and
`Wan-Video/Wan2.2@1ea34ff48f87168174e12956e200b1d908b1c5ff`.

From the project root, set the canonical model directories and a fresh private
rebuild area. Adjust these owner-controlled paths for the new host:

```bash
export TULSHE_STORY_LTX_WEIGHTS=/raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3
export TULSHE_STORY_WAN_WEIGHTS=/raid/arup/.cache/tulshe-models/Wan2.2-TI2V-5B/921dbaf3f1674a56f47e83fb80a34bac8a8f203e
export TULSHE_STORY_REBUILD="$PWD/.data/story-rebuild-new"
umask 077
mkdir -m 700 "$TULSHE_STORY_REBUILD"
```

For the public Wan snapshot, the following host-only example downloads exactly
the 12 tracked paths, including the `.pth` weights and nested tokenizer files.
It uses Python's standard library, as did the deployment's public staging
helper; it reads no Hugging Face token, token file or ambient proxy credentials.
The destination must be new. Each file is streamed into a new regular inode,
checked against the tracked size and SHA256, and kept owner-private. No model
or GPU is loaded. Reserve at least 34.3 GB for these files. An interrupted run
retains its incomplete directory for inspection; choose a fresh destination
before running this example again.

```bash
.venv/bin/python - <<'PY'
import hashlib, json, os, stat
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, ProxyHandler, build_opener
from services.workers.media.native import story_video_spec as spec

os.umask(0o077)
wanted = spec.manifest('video-wan22')
repo = 'Wan-AI/Wan2.2-TI2V-5B'
revision = '921dbaf3f1674a56f47e83fb80a34bac8a8f203e'
assert wanted['model_id'] == repo and wanted['upstream_revision'] == revision
assert len(wanted['files']) == 12
assert sum(row['size_bytes'] for row in wanted['files']) == 34201521212
root = Path(os.environ['TULSHE_STORY_WAN_WEIGHTS'])
assert root.is_absolute() and root.resolve() == root
assert not root.exists() and not root.is_symlink()
root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
parent = root.parent.stat()
assert parent.st_uid == os.getuid() and not parent.st_mode & 0o022
root.mkdir(mode=0o700)
assert stat.S_IMODE(root.stat().st_mode) == 0o700
opener = build_opener(ProxyHandler({}))
headers = {'User-Agent': 'Tulshe-pinned-public-Wan-staging/1.0',
           'Accept-Encoding': 'identity'}
metadata_url = f'https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true'
with opener.open(Request(metadata_url, headers=headers), timeout=120) as response:
    raw = response.read(1024 * 1024 + 1)
assert len(raw) <= 1024 * 1024
metadata = json.loads(raw)
assert metadata['sha'] == revision
assert metadata.get('private') is False and metadata.get('gated') is False
assert metadata.get('cardData', {}).get('license') == 'apache-2.0'

for row in wanted['files']:
    relative = Path(row['path'])
    assert not relative.is_absolute() and '..' not in relative.parts
    target = root / relative
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    assert target.parent.resolve() == target.parent
    url = f'https://huggingface.co/{repo}/resolve/{revision}/' + quote(row['path'], safe='/')
    checksum, total = hashlib.sha256(), 0
    with opener.open(Request(url, headers=headers), timeout=120) as response, target.open('xb') as output:
        while True:
            block = response.read(8 * 1024 * 1024)
            if not block:
                break
            total += len(block)
            assert total <= row['size_bytes']
            checksum.update(block)
            output.write(block)
        output.flush()
        os.fsync(output.fileno())
    info = target.lstat()
    assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
    assert info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
    assert total == info.st_size == row['size_bytes']
    assert checksum.hexdigest() == row['sha256']
    print(row['path'], 'verified')

with (root / 'snapshot-manifest.json').open('x') as output:
    json.dump(wanted, output, sort_keys=True, indent=2)
    output.write('\n')
    output.flush()
    os.fsync(output.fileno())
print('Exact public Wan snapshot staged; run the full hash gate below.')
PY
```

Run this mandatory full hash gate after staging both snapshots. It reads every
declared file again before creating any missing manifest, preserves an existing
matching manifest and starts no model:

```bash
.venv/bin/python - <<'PY'
import hashlib, json, os, stat
from pathlib import Path
from services.workers.media.native import story_video_spec as spec
for capability, variable in [('video-ltx25', 'TULSHE_STORY_LTX_WEIGHTS'),
                             ('video-wan22', 'TULSHE_STORY_WAN_WEIGHTS')]:
    root = Path(os.environ[variable])
    assert root.is_absolute() and root.resolve() == root
    wanted = spec.manifest(capability)
    for row in wanted['files']:
        path = root / row['path']
        assert path.resolve() == path
        with path.open('rb') as stream:
            info = os.fstat(stream.fileno())
            assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            assert info.st_nlink == 1 and info.st_size == row['size_bytes']
            assert hashlib.file_digest(stream, 'sha256').hexdigest() == row['sha256']
    target = root / 'snapshot-manifest.json'
    if target.exists():
        assert not target.is_symlink() and json.loads(target.read_text()) == wanted
    else:
        with target.open('x') as output:
            json.dump(wanted, output, sort_keys=True, indent=2)
            output.write('\n')
        target.chmod(0o600)
    print(capability, 'exact snapshot verified')
PY
```

## Build and install stopped cells

Freeze the native source closure before building. The
[source-layer builder](../../infra/gpu/story_video_build.py) requires the exact
base tag/ID pair, copies only `services/` into an offline build context and
records the current closure digest. Supplying `--models` also performs the
complete offline model/source hash gate. CPU package and source checks attach
no GPU and load no native pipeline.

```bash
.venv/bin/python -m infra.gpu.story_video_build \
  --capability video-ltx25 --area "$TULSHE_STORY_REBUILD/ltx-build" \
  --models "$TULSHE_STORY_LTX_WEIGHTS"
.venv/bin/python -m infra.gpu.story_video_build \
  --capability video-wan22 --area "$TULSHE_STORY_REBUILD/wan-build" \
  --models "$TULSHE_STORY_WAN_WEIGHTS"
```

Retain each new `image-readiness.json` and build log. Rebuilding can produce a
different image ID; use that build's own readiness and installed identity.
Changes within `story_video_spec.source_digest()` require a new source-layer
build. Read the current closure with
`.venv/bin/python -c 'from services.workers.media.native.story_video_spec import source_digest; print(source_digest())'`
and bind it to this build's readiness receipt. Port or source changes require
their own image and verification evidence.

The [installer](../../infra/gpu/story_video.py) borrows only the existing owned
WAN cell's decoder-broker mounts and controller template. `plan` reads only.
`stage` creates and publishes a stopped cell; it downloads nothing, starts no
model and changes no application flag. Complete one staging operation before
other Docker inventory changes. Before activation, confirm native service ports
18122 (LTX) and 18121 (Wan) are free. Preserve existing listeners. A changed
profile port requires matching spec/controller/config updates and a new source
build; an arbitrary CLI override will be refused.

```bash
.venv/bin/python -m infra.gpu.story_video plan \
  --capability video-ltx25 --weights-root "$TULSHE_STORY_LTX_WEIGHTS" \
  --image-readiness "$TULSHE_STORY_REBUILD/ltx-build/image-readiness.json"
.venv/bin/python -m infra.gpu.story_video stage \
  --capability video-ltx25 --weights-root "$TULSHE_STORY_LTX_WEIGHTS" \
  --image-readiness "$TULSHE_STORY_REBUILD/ltx-build/image-readiness.json"
.venv/bin/python -m infra.gpu.story_video plan \
  --capability video-wan22 --weights-root "$TULSHE_STORY_WAN_WEIGHTS" \
  --image-readiness "$TULSHE_STORY_REBUILD/wan-build/image-readiness.json"
.venv/bin/python -m infra.gpu.story_video stage \
  --capability video-wan22 --weights-root "$TULSHE_STORY_WAN_WEIGHTS" \
  --image-readiness "$TULSHE_STORY_REBUILD/wan-build/image-readiness.json"
```

Cell names are `tulshe-story-ltx-gpu4` and `tulshe-story-wan-gpu4`. The host
credentials, launch profile and private cell directory live under
`.data/story-video/ltx/` and `.data/story-video/wan/`. Each folder contains an
owner-private `service.token`, exact 11-field `profile.json`, disabled
`runtime.json` and original staging journal. Mounts include read-only `/models`,
profile and token; the private runtime and shared physical lock remain outside
Git. Host limits are 192 GiB memory, 8 CPUs, 512 PIDs, 2 GiB `/tmp` and 4 GiB
shared memory. Activation requires 73,728 MiB free VRAM for LTX or 49,152 MiB for
Wan, with a 1,200-second startup window.

The installer attests Docker's effective environment, including immutable image
defaults appended to the requested environment. Keep original create intents,
stopped cells and publication journals when a normalization or identity gate
refuses a stage. A retry must recover its original exact identity; replacement
is a separately reconciled operator action.

## Publish application configuration coherently

Before migration or configuration publication, drain accepted jobs, active or
uncertain preparation work and pending private-runtime purges. Establish the
deployment's maintenance/quiescence gate, then stop application services with
`.venv/bin/python tools/dev-services.py stop all`. Preserve foreign workloads and earlier
controller, settings and inventory receipts.

Apply migrations through the reviewed main database environment, including
[045_model_preparations_story_video.sql](../../services/api/migrations/045_model_preparations_story_video.sql)
and [046_video_prompt_plans.sql](../../services/api/migrations/046_video_prompt_plans.sql).
Migration045 adds only the two exact capability/device4 preparation pairs and increases
the media pool's admitted planning ceiling to 21,600,000 ms. Physical execution
remains exclusive. Migration046 adds durable planning/stage records, the
single-video-admission constraint and eligible erasure of planning provenance;
it does not replace native model identities or rewrite old financial terms.
Use the existing migration procedure after verifying the
main database's owner, database and system identifier; avoid development seeding
against an existing deployment. With services stopped and the maintenance gate
held, the following loads the checked private environment, verifies the main
identity and applies pending migrations:

```bash
.venv/bin/python - <<'PY'
import os, runpy
from pathlib import Path
root = Path.cwd().resolve()
reader = runpy.run_path('tools/model-preparation.py',
                       run_name='tulshe_settings_reader')['environment']
os.environ.update(reader(root / '.data/runtime-env.json'))
from services.api import db, model_preparation
with db.transaction() as connection:
    model_preparation.main_identity(connection)
db.migrate()
print('Reviewed main identity verified; migrations applied.')
PY
```

The new private shared runtime path is exactly
`ROOT/.data/story-video/runtime.json`. Build its two targets from the installer
receipts using the tracked constructor:

```bash
.venv/bin/python - <<'PY'
import json, os
from pathlib import Path
from services.api.model_preparation import private_bytes
from services.workers.media.native import story_video_spec as spec
os.umask(0o077)
root = Path.cwd().resolve()
targets = {}
for capability in ('video-ltx25', 'video-wan22'):
    profile = spec.profile(capability)
    folder = root / '.data/story-video' / profile['engine']
    staged = json.loads(private_bytes(folder / 'runtime.json'))
    assert staged['schema_version'] == '1.0.0'
    assert set(staged['targets']) == {profile['target']}
    target = staged['targets'][profile['target']]
    expected = spec.runtime_target(capability, target['runtime_image_digest'],
                                   str(folder / 'service.token'), enabled=False)
    assert target == expected
    assert json.loads(private_bytes(folder / 'profile.json')) == spec.launch_profile(capability)
    targets[profile['target']] = {**target, 'enabled': True}
candidate = root / '.data/story-video/runtime-story-new.json'
with candidate.open('x') as output:
    json.dump({'schema_version': '1.0.0', 'targets': targets}, output, indent=2)
    output.write('\n')
candidate.chmod(0o600)
print('Private runtime candidate created; no app settings published.')
PY
```

Each target has exactly 18 fields: target/capability/model/release, checkpoint,
device/pool/execution ceiling, width/height/frame rate, native-source and model
revisions, adapter digest, base URL, enabled flag, runtime image and token-file
path. Keep tokens in their files. Preserve the disabled installer receipts and
publish an owner-private, reviewed aggregate atomically at the canonical path.
The launch files must equal `spec.launch_profile(capability_id)` byte-for-value;
the model/source/Python paths are `/models`, `/opt/ltx-src`, `/opt/ltx/bin/python`
or `/models`, `/opt/wan-src`, `/opt/wan/bin/python` respectively.

Merge these settings into private canonical `.data/runtime-env.json` and the
corresponding service environments, preserving existing settings and targets:

```text
TULSHE_GPU_PROFILE=two-a100
TULSHE_STORY_LTX_ENABLED=1
TULSHE_STORY_WAN_ENABLED=1
TULSHE_STORY_VIDEO_RUNTIME_FILE=ROOT/.data/story-video/runtime.json
TULSHE_MODEL_PREPARATION_ENABLED=0
```

Here `ROOT` means the actual absolute project root. The controller's
`private_token()` selector must recognize **`TULSHE_STORY_TOKEN_FILE`** and attest
its exact read-only token mount. Use the current
[controller](../../infra/gpu/two_a100.py), whose selector includes that key.
A missing selector refuses loading before quotes, jobs or credit holds. Any
original uncertain activation must be reconciled with its immutable activation
record and audit trail; preserve that receipt and refresh the source-bound
inventory after a controller fix.

Create a fresh inventory with the trusted main-environment wrapper:

```bash
TULSHE_MODEL_PREPARATION_OPERATOR=1 .venv/bin/python tools/model-preparation.py \
  --write-inventory "$PWD/.data/model-preparation/inventory-story-new.json"
```

The fully enabled reference deployment has **11 preparation profiles**: the
original text, pair-image, 64K text, base-image, song, lightweight video,
native720 video, performer Wan and audio-driven LTX profiles, plus the new two.
On another host the inventory must exactly equal the genuinely installed and
configured profile set. Enabling a missing optional profile fails closed.
Preserve older inventories; publish the new inventory path through
`TULSHE_MODEL_PREPARATION_INVENTORY_FILE`, set
`TULSHE_MODEL_PREPARATION_ENABLED=1` consistently, and start all application
services coherently with `.venv/bin/python tools/dev-services.py start all` before reopening
admission. The new **`video-planning`** service runs
`services.api.video_planning_worker`; `start all` includes it. The current
reference deployment has eighteen application services. API, workers,
preparation consumer and planning coordinator must share the same settings
and source revision. Ordinary pinned Qwen3.5-9B text service on physical
GPU0 must be configured and available: planning uses its existing admitted
text route, with normal usage, moderation and accounting. It does not create
an extra GPU cell or load the GPU4 video model before approval.

Browser preparation uses one original key and reserves no credits. Story
preparation has a five-minute queue waiting bound and a thirty-minute receipt
expiry. Ready requires fresh authenticated exact health. Per-job model loading
occurs inside an offline subprocess; prepared health does not claim resident
GPU weights or a completed forward pass. Docker device requests and the actual
worker's single-A100 namespace check establish placement. CDI normalization of
`NVIDIA_VISIBLE_DEVICES` to `void` is accepted only with the remaining exact
physical4/offline/lock gates.

## Verification and operation

Run the focused CPU suites, including controller token selection, before
enabling the new profiles:

```bash
.venv/bin/python -m pytest -q \
  services/workers/media/native/test_story_video.py \
  services/workers/media/native/test_story_video_client.py \
  services/workers/media/native/test_story_ltx_binding.py \
  services/workers/media/native/test_story_wan.py \
  services/api/test_story_video.py services/api/test_model_preparation_story.py \
  infra/gpu/test_story_video.py infra/gpu/test_story_video_build.py \
  infra/gpu/test_two_a100.py
```

Owned PostgreSQL source, cancellation, safety-hold and ledger tests require a
fresh disposable database and its nonce-bound custody receipt. Their guards
reject the main/default database. Follow the verification harness rather than
pointing those tests at a running application's database.

Through the ordinary web composer, verify prompt-only LTX and Wan, the selected
durations, optional image/audio inputs, original source integrity, complete
isolated frame/audio decode, browser playback and downloaded-file hash. Observe
the original quote/job, final charge and private payload-purge acknowledgement.
Test cancellation and lost acknowledgements without re-dispatching inference.
Source deletion must cancel matching queued/running/held story jobs, release
the hold and request cancellation/purge of their original native attempts.

When accessing a server-hosted development client from a laptop, keep the server
application services running and tunnel its loopback web port:

```bash
ssh -N -L 5173:127.0.0.1:5173 USER@SERVER
```

Open `http://localhost:5173` locally. The web development proxy connects to its
server-side API. Final campaign receipts, rather than this procedure, establish
which native/browser combinations were completed on a particular host.
