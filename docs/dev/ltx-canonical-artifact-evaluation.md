# Canonical retained-artifact CPU evaluation

The local entrypoint is `python -m services.model_lab.evaluation_runner`. It
authenticates one original, completed baseline/candidate pair, decodes the exact
retained MP4 bytes, runs the existing decoded-frame observation producer, and
rechecks current authorization before retaining a private execution receipt.
It submits no model jobs, changes no database rows, and reads no dataset split,
archive, training checkpoint or model weights. It is a foundation for evaluation
execution; it does not implement qualified semantic or camera scoring.

The server adapter in `services/api/model_lab_evaluation_inputs.py` requires:

- A current staff account with editing membership and the exact current
  campaign/head/configuration and dataset digest pinned in the operator profile.
- The original completed `production_evaluation` parent and all nine completed
  agent calls/seven role tasks. Failed parents and candidate-only protected
  safety parents are rejected.
- Exactly two original completed children, distinct jobs/assets, identical
  accepted prompt/settings/geometry/sample/seed, authenticated native receipt,
  drained native process and restored prior profile.
- Original closed worker lease/outbox completion, no replacement lease or clock
  anomaly, and an acknowledged matching runtime payload purge.
- Current job/project/source retention and normal asset rights checks. The
  existing canonical child reader verifies reference-source rights and bytes,
  including retained reference images when the original pair used one.

The bridge does not acquire workspace or parent row locks. Each capture occurs
in its own read-only SQL transaction. Encoded output copying and all codec work
occur after that transaction closes. The normal encrypted asset context provides
temporary plaintext; its cleanup errors propagate. Original asset files and
their retention state are never rewritten. A canonical metadata fingerprint is
rechecked before each variant, after decoding, after snapshot cleanup and during
later read-only receipt verification. Permission or source withdrawal makes the
result unavailable; the immutable original experiment is never replayed.

## Operator profile and execution

Use an isolated CPU environment containing the project's API dependencies and
`numpy==2.2.6` on Python 3.12. The normal API environment need not gain NumPy.
OpenCV is unnecessary for this generated-video path: intrinsics remain unknown,
so the reused camera observer abstains before camera recovery. A future known-K
method needs its own independently reviewed contract and dependencies.

From the repository root, provision a separate environment using the checked-in
`services/model_lab/evaluation-requirements.txt`, which includes the existing
API dependency lock and the exact numerical version:

```bash
python3.12 -m venv /absolute/private/evaluation-cpu-venv
/absolute/private/evaluation-cpu-venv/bin/python -m pip install \
  -r services/model_lab/evaluation-requirements.txt
```

Use an approved local wheelhouse with pip's `--no-index --find-links` options
when offline. This setup needs no GPU packages, model weights or CV2. Run the
commands below from the exact pinned repository checkout using that environment's
Python. The application database/normal encryption configuration must be supplied
by the local operator; no key values belong in the profile or Git.

Print an **unready** profile template without DB, codec or media access:

```bash
python -m services.model_lab.evaluation_runner --print-profile-template
```

An operator must fill the template from the actual canonical completed parent,
not a browser submission: workspace/operator/campaign IDs, exact head and
campaign/experiment configuration digests, dataset digest, a fresh action ID,
and a preexisting private output root. The template's invalid placeholders fail
before asset access. Freeze it as an owner-only regular `0600` JSON file, in a
private directory, and retain its independently obtained SHA-256. Its source map
must equal the exact checkout's `source_pins()`; future source changes require a
new prospective profile and namespace.

Both codec entries require absolute canonical executable paths and exact
SHA-256 values for trusted local static `ffmpeg` and `ffprobe`. Codec files may
not be group/world writable. No arbitrary decoder, scorer command or caller
module can be supplied. This is the separately controlled CPU host-codec path,
not a change to the production asset broker or its output cap.

```bash
python -m services.model_lab.evaluation_runner \
  --profile /absolute/private/evaluation-profile.json \
  --expected-profile-sha256 EXTERNALLY_RETAINED_SHA256
```

The command's output contains the private receipt path and digest. It never
returns raw worker lease tokens, signing keys, model files or decoded pixels.
The durable intent precedes snapshot creation and child processes. Any existing
action directory, including an empty or partial directory, is status-only; a
retry cannot submit or replace original work. Failure retains its original
intent and bounded partial private files for explicit reconciliation. Successful
execution deletes only its own MP4/RGB snapshots before publishing the receipt.
Do not manually empty an uncertain namespace to retry it.

Later, authenticate the original private receipt against a separately retained
digest and current canonical metadata/encoded bytes, without decoding again:

```bash
python -m services.model_lab.evaluation_runner \
  --profile /absolute/private/evaluation-profile.json \
  --expected-profile-sha256 EXTERNALLY_RETAINED_PROFILE_SHA256 \
  --verify-receipt-sha256 EXTERNALLY_RETAINED_RECEIPT_SHA256
```

This is local operator evidence, not a signed external certificate. Read-only
verification explicitly reports `decode_recomputed:false`. The expected private
receipt hash authenticates the retained original execution claim; rechecking
metadata and encoded bytes is not a new independent numerical evaluation.

## Fixed decoding and resource policy

Only MP4/MOV demuxing, H.264 video and AAC audio are supported. External data
references are disabled; protocols are restricted to `file,pipe`. No hardware
decoder is selected. One decoder/filter/output thread is requested. Each own
codec child has a 2 GiB address-space limit, bounded CPU/wall time, closed
standard input, bounded stdout/stderr, and original-process-only termination on
failure. No Docker, GPU, provider or peer-process operation exists in this code.

The profile can only tighten the maxima: 64 MiB encoded bytes per variant,
192 MiB decoded RGB bytes per variant, 240 frames and 600 seconds for the entire
operation. Before reading outputs it requires a conservative profile ceiling for
both maximum encoded and raw snapshots plus 16 MiB of metadata; the template
allows 544 MiB and the hard ceiling is 768 MiB. The output root must be empty
before original admission and dedicated to this finite profile; the bridge is
not a disk-space reservation or concurrent shared-disk allocator.
Blocking storage syscalls and whole-host resource availability are not an
end-to-end latency guarantee.

`ffprobe` retains actual integer presentation timestamps and the stream's
rational time base. Every original video frame must match accepted dimensions
and the canonical frame count. A strict whole audio/video null decode precedes
the raw RGB decode. `-err_detect explode`, `-xerror`, passthrough frame timing,
exact byte counts and read bounds prevent a truncated prefix from masquerading
as a complete clip. No resize, crop, seek, FPS conversion or frame truncation
occurs. Raw bytes are hashed again after observation, before deletion.

## Closed dispatch and qualification blockers

`method_dispatch()` emits an exact input-scope digest and three endpoint records:
`primary`, `prompt_adherence`, `temporal_stability`. The executable registry is
currently empty. All three values are null, qualified flags are false, and
`scientific_output_emitted:false`. A caller's positive certificate, command or
score cannot install an implementation. `scientific_report()` rejects conversion
to the scientific measurement-report schema. Nothing writes canonical measured
units, powers a cohort, closes a T0–T9 result or authorizes release.

Future reviewed dispatch entries must jointly bind a repository-owned executable
implementation, exact method source/policy digests, a trusted current canonical
qualification reference, supported generated domain/intrinsics, dataset and
evaluation manifest, sample/group/seed and accepted settings. Those code paths
must recheck the certificate and method source before execution and registration;
adding a profile field or a `qualified:true` boolean is insufficient.

The retained blocker profile specifies the required independent inputs:

| Endpoint | Missing inputs and executable work |
| --- | --- |
| Camera command | Independently established static-background identity; historical published-axis converter provenance; subject/world anchors for orbit/radial commands; generated-domain unknown-K applicability/calibration; fresh independent camera-command qualification. Existing v4 conditional optical rotation is not this endpoint. |
| Prompt adherence | A bounded executable semantic method, independent prompt/reference judgments and generated-domain calibration. Text hashes and a model's own verdict do not establish adherence. |
| Temporal stability | An executable content/temporal method, independent reference judgments, motion/cut/illumination/frozen-output controls and generated-domain calibration. RGB differences alone cannot establish temporal quality. |

Independent reviewers, held-out labels and calibrated methods are still required.
The old exposed v4 benchmark, negative qualification and unknown-K abstention
remain unchanged. This module does not choose between historical archive axis
hypotheses or promote the earlier 116/480 conditional coverage to primary
qualification. Rights, safety, human review, powered cohorts, actual budget and
release gates remain separate.

## Synthetic verification

API tests use inert SQL and explicitly doubled canonical-reader boundaries;
they execute no real DB, keys or assets. Numerical tests use original in-memory
RGB, synthetic encoded placeholders, a labelled decoder double and owned small
Python subprocesses. They do not claim an actual codec or native model run.

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/api/test_model_lab_evaluation_inputs.py

.data/datasets/kubric5d/venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/model_lab/test_evaluation_runner.py tools/test_ltx_video_observations.py
```

All new code is outside the existing native image, private API, scientific and
phase source closures. No existing source file, qualification reader, database
schema, timer, image or runtime configuration changes. Actual retained-pair
DB/encryption/codec integration is a separate operator verification step.
