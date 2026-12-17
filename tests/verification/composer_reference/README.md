Actual-main reference composer verification
==========================================

These checks use the running application at `http://localhost:5173` and API at
`http://localhost:8000`. Chromium disables GPU rendering. The coordinator must
first deploy the source, refresh the model preparation inventory and confirm
that native model preparation is restricted to physical A100s **0 and 4**.
The runner never activates GPUs or restarts services directly.

Each mutation case has a permanent original-intent journal and a separate
process lock. There is at most one `video-run` and one `image-run` admission
in this campaign, including failed or uncertain requests. They may overlap:
start the image case only after the video plan is approved and its canonical
video job is acknowledged, so model preparation cannot interrupt its planner.
The browser accounts for the other case's canonical hold when inspecting the
shared wallet. The independent audit must still inspect both ledger journals.
No credits are granted and no paid operation is retried.

Run from the deployed repository with its Python environment:

```sh
.venv/bin/python -m pytest -q tests/verification/composer_reference/test_verifiers.py

.venv/bin/python tests/verification/composer_reference/normalization_preflight.py \
  --broker-directory /raid/arup/tulshe/.data/conditioned-runtime/broker \
  --decoder-runtime /raid/arup/tulshe/.data/decode-runtime.json \
  --output /raid/arup/tulshe/.data/NEW-PRIVATE-NORMALIZATION-PREFLIGHT

.venv/bin/python tests/verification/composer_reference/main_canary.py --smoke

.venv/bin/python tests/verification/composer_reference/main_canary.py --video-controls
```

The CPU preflight exercises the real existing decoder broker and the API's
normalization helper for all eight JPEG EXIF rotations/reflections. It checks
orientation against an independent Pillow oracle, exact crop pixels, preserved
aspect before the final small grid crop, full isolated decoding and unchanged
original checksums. Only self-created geometric artwork enters the host oracle.
There are no database or native model calls in that preflight.

`--smoke` permits only fixture login and reads. `--video-controls` additionally
uploads one synthetic oriented JPEG, permits one free normalization request,
and checks that all twelve model/format combinations accept30seconds without a
crop checkbox, manual compatibility-copy action, quote, plan or job. It does
**not** demonstrate completed30second native generation.

The following two opt-in checks generate real native outputs. Supply the exact
current deployed image/checkpoint/adapter pins from the approved local runtime
configuration, without copying credential values into arguments or artifacts:

```sh
.venv/bin/python tests/verification/composer_reference/main_canary.py --video-run \
  --expected-release ltx25-formats-49b093a3-v2 \
  --expected-image sha256:REPLACE_WITH_DEPLOYED_IMAGE_DIGEST \
  --expected-checkpoint REPLACE_WITH_CHECKPOINT_DIGEST \
  --expected-adapter REPLACE_WITH_ADAPTER_DIGEST

.venv/bin/python tests/verification/composer_reference/main_canary.py --image-run \
  --expected-release flux2-klein-e7b7dc27-d037-reference-v1 \
  --expected-image sha256:REPLACE_WITH_DEPLOYED_IMAGE_DIGEST \
  --expected-checkpoint REPLACE_WITH_CHECKPOINT_DIGEST \
  --expected-adapter REPLACE_WITH_CONDITIONING_ADAPTER_DIGEST
```

The video case has a maximum **345credits**: up to120for one bounded creative
planner/critic proposal and225for one480p16:9,30second LTX video with the
automatically normalized reference. It permits one advertised free model
preparation. It watches the original job for up to100minutes after admission,
then verifies circular progress,720frames at24fps, browser playback of the
full30seconds and exact downloaded bytes. This is a functional test, not a
promise of face identity, perceptual quality or throughput.

The image case has a maximum **150credits** and accepts only the published
positive price within that bound. Starting with **Create image → Auto**, it
uploads one arbitrary, non-grid, oriented JPEG. The application must normalize
it to one PNG reference automatically, choose the native reference-edit model,
prepare it automatically if advertised, and submit exactly one quote/job. The
native result must bind the normalized source and retain the original upload.

Across both paid cases the maximum is **495credits**, using existing balance.
`--account bob` can select the existing Beta account if it already has enough
balance; the default is Alice/Alpha. The verifier never funds an account.

Raw receipts, authenticated media links, source fixtures and downloads remain
under `.data/composer-reference-main-canary/` with private permissions. The
runner prints only status and the retained state location. After an interrupted
acknowledged job, resume **GET-only** observation (apart from login/chat-open):

```sh
.venv/bin/python tests/verification/composer_reference/main_canary.py \
  --observe-only /raid/arup/tulshe/.data/composer-reference-main-canary/ORIGINAL-RUN
```

If admission acknowledgement is missing, inspect and recover the original
idempotency receipt without submitting a replacement. Never delete intent
journals or locks to make another paid attempt possible. Commit only sanitized
audit summaries; private runtime files and media URLs are not reproducibility
artifacts.

`--observe-only` also accepts an original `video-controls` case whose upload and
single free copy were acknowledged. It opens the retained chat and uses GETs to
verify the existing original and the public `reference_copy` lineage, then
checks all twelve30second controls without another upload, copy or paid POST.
Observation reports are written to a fresh `observations/` subdirectory, so the
original report and runner log are preserved.

There is one narrowly bounded recovery for the known video client gate that
aborted its original plan request before forwarding it upstream. After an
operator independently verifies zero plans, quotes and jobs for that exact
chat/project, its private `unsubmitted-attestation.json` can authorize:

```sh
.venv/bin/python tests/verification/composer_reference/main_canary.py \
  --resume-unsubmitted /raid/arup/tulshe/.data/composer-reference-main-canary/ORIGINAL-VIDEO-RUN
```

The proof must be owned/private, at most30minutes old, bind the unchanged state
file checksum, sources, chat, project and existing unsubmitted turn, and contain
its original turn idempotency key. The runner preserves the failed report and
state snapshot, persists a single continuation intent, restores the original
turn key in the browser and verifies that the turn POST returns the same turn.
It permits no new upload, copy or chat, then submits the original30second plan
and job at most once within the same345credit limit. A changed or already
resumed case is rejected. Every future plan attempt records its exact request
body/key privately before validating or forwarding it.

An attested terminal compiler failure has a separate, single revised-request
case. It never resumes or overrides the blocked proposal:

```sh
.venv/bin/python tests/verification/composer_reference/main_canary.py --video-run \
  --after-compiler-fix /raid/arup/tulshe/.data/composer-reference-main-canary/ORIGINAL-VIDEO-RUN \
  --expected-release ltx25-formats-49b093a3-v2 \
  --expected-image sha256:REPLACE_WITH_DEPLOYED_IMAGE_DIGEST \
  --expected-checkpoint REPLACE_WITH_CHECKPOINT_DIGEST \
  --expected-adapter REPLACE_WITH_ADAPTER_DIGEST
```

The original folder's private `compiler-fix-attestation.json` must prove that
the original critic blocked the compiler-introduced camera cut, all five text
calls settled100credits with zero holds, and no native video quote/job was
accepted. It also binds the completed20credit image, deployed corrected
compiler source hash and ancestor fix commit. The revised request uses a new
chat, original upload, normalized copy, turn and plan with explicit uninterrupted
shot/timing-beat wording. Its intent variant and source revision remain in the
new case state. There can be only one such case globally, and the ordinary
original-intent restriction remains in force. The maximum revised budget is
345credits, so the100settled failure +20image +345revision is **465credits**,
within the existing495credit campaign cap. A terminal plan failure is captured
immediately and ends the case without approval, native admission or another
revision.

Reproduce CPU and owned-database checks
--------------------------------------

Run parser/routing and verifier checks without invoking a model:

```sh
.venv/bin/python -m pytest -q services/api/test_video_planning_protocol.py \
  services/api/test_image_routing.py services/api/test_model_preparation_media.py \
  tests/verification/composer_reference
```

Database suites require an explicitly owned disposable PostgreSQL instance.
Do not point these tests at the application database. The existing custody
helper pins the image, publishes only on a fresh loopback port and removes
only its own nonce-labelled container, volume and network:

```python
import os, secrets, subprocess, sys
from pathlib import Path
from tests.verification.owned_postgres import owned_postgres

folder = Path('.data').resolve() / ('reference-cpu-' + secrets.token_hex(6))
with owned_postgres(folder) as (dsn, receipt):
    env = {**os.environ, 'DATABASE_URL': dsn, 'TULSHE_PROFILE': 'cpu-dev',
           'TULSHE_MODEL_PREPARATION_ENABLED': '0',
           'TULSHE_MODEL_PREPARATION_OWNED_TEST': '1',
           'TULSHE_VERIFY_PG_CUSTODY_FILE': str(folder / 'custody.json'),
           'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void'}
    modules = ['test_reference_copy_owned', 'test_image_reference_copy_owned',
               'test_image_edit', 'test_image_edit_publication', 'test_conditioning',
               'test_model_preparation_owned', 'test_video_planning_owned',
               'test_video_planning_budget_repair_owned',
               'test_video_planning_dependencies_owned']
    subprocess.run([sys.executable, '-m', 'pytest', '-q',
                    *['services/api/' + name + '.py' for name in modules]],
                   env=env, check=True)
```
