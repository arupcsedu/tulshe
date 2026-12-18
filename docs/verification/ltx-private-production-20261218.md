# LTX-2.5 private production comparison verification

The next prerequisites in the [sequential dataset plan](../dev/ltx25-dataset-curriculum-plan.md)
are implemented and verified on physical A100s **0 and 4**. The web dashboard
completed a matched base-versus-S00-adapter pair with real native MP4 outputs.
**No dataset, T0–T9 technique matrix, quality improvement or release is complete.**
Kubric remains the current stage; Multiface, DL3DV and FineVideo remain locked.

## Implemented behavior

The private comparison uses the normal authenticated application, seven agent
roles, canonical job admission, credit checks, safety/retention pipeline and
encrypted retained artifacts. The master plans, three developers form a wave,
the master executes, three verifiers form a wave and the master concludes.
Nine real model calls run through GPU 0 admission; video runs on GPU 4. The
candidate is admitted after the baseline completes, drains CUDA, restores the
prior profile and publishes its retained asset. GPU admission controls actual
concurrency.

An independent private runtime verifies the exact adapter factor bytes and
observes the actual upstream fuser writing every approved target in both LTX
stages. The original Story and training cells remain separate. The qualified
private serving scope is S00 rank 4, `outer_qv`, 32 factors and 16 targets; other
ranks, target sets and reference configurations need their own serving checks.

The dashboard displays actual baseline/candidate job states, a circular activity
indicator and authenticated MP4 previews. It also displays retained job
measurements: pipeline wall time, clip duration, frame count, dimensions and
codec. A lost submission acknowledgement recovers the original request through
GET; it does not create a replacement generation.

The initial live attempt failed after five text calls because the member's
600-credit daily ceiling could not admit the full 630-credit workflow. No GPU 4
video was admitted. That failed experiment and its 100-credit charge are
preserved. Admission now checks the complete frozen budget before inserting
the parent or starting agent work. The authorized test member's daily spending
ceiling is 50,000; no wallet credit was granted. The successful attempt uses a
new immutable pair and preregistered request identity.

## Actual native and browser results

Completed pair: `kubric-s00-serving-20261218-v2`.
Canonical experiment: `lab_92825ccedf774fb99d8ed51d92531b69`.
Both variants used the same original synthetic robot/orbit prompt, seed 42,
five-second 480p 16:9 profile, 30 first-stage steps and pinned refinement policy.
There was no reference image. The candidate used the existing two-update S00
resource-probe adapter at strength 1.0; no new training ran in this batch.

| Result | Baseline | S00 candidate |
| --- | --- | --- |
| Native completion | Passed | Passed |
| Output | 5s, 854×480, 120 frames, H264+AAC | 5s, 854×480, 120 frames, H264+AAC |
| Pipeline wall time | 447.27s | 435.18s |
| MP4 bytes | 210,208 | 207,132 |
| Browser download, hash and playback metadata | Passed | Passed |
| Native signature, custody and full sandbox decode | Passed | Passed |

All nine agent calls completed across seven roles, with authoritative usage of
69,111 input and 2,000 output tokens. The whole successful experiment took
1,180.15 seconds, approximately 19 minutes 40 seconds, and charged 630 virtual
credits across eleven canonical jobs. Together with the preserved first failed
attempt, this batch charged 730 credits. Virtual credits and pipeline wall time
are **not** actual USD cost or physical GPU occupancy. One pair cannot establish
latency improvement, reliability bounds or visual/camera quality.

Candidate adapter SHA256:
`8f98fc8cbb8f2a72953e12c2e9785878c482d71f9a6fa2e7a46590bc80eb5057`.
The real fuser audit verified 32 loaded factors and all 16 target writes in each
stage, with four patch calls per stage. Distinct output hashes alone are not
evidence of a better model. Both `quality_qualified` and `release_qualified`
remain false.

The actual browser submitted one create request. Later browser observations,
including one after the final package refresh, submitted zero generation or
training requests and verified both existing retained MP4s and their displayed
measurements. The strict paired verifier binds the browser request to canonical
parent/child jobs, native signatures, adapter audits, host custody and full MP4
decoding. [Native evidence](../../artifacts/verification/ltx-private-production-20261218/native-serving.json)
and [final browser checks](../../artifacts/verification/ltx-private-production-20261218/final-web-checks.json)
contain sanitized hashes and measurements.

## Validation data isolation and deployment

Camera calibration now requires a manifest digest from the trusted registered
import receipt. It selects validation records before opening assets and scores
owner-private, hash-verified video/pose snapshots through root-anchored no-follow
descriptors. Changed paths or source bytes cannot redirect scoring. It avoids
train/test records and media, reference images and the source archive. Snapshot
storage is bounded to 4 GiB and cleanup precedes report publication.

Forty-four synthetic CPU cases passed, including independent repetition. A live
scope check opened seven dataset files for one validation clip and verified
932,925 snapshot bytes and cleanup. It performed no camera estimation or GPU
work. The historical failed camera diagnostic and its scoring method remain
unchanged. In older reports, `test_records_used=0` described scored records;
the older full import revalidation still opened corpus files. See the
[input-scope proof](../../artifacts/verification/ltx-private-production-20261218/validation-scope-fence.json)
and [camera runbook](../dev/kubric-camera-evaluation.md).

The changed ML source closure required a CPU rebuild and controlled replacement
of the stopped training cell. The previous image/container is preserved stopped;
the replacement also remains stopped. Offline import/JIT checks passed and the
original pilot's private attestation and preparation inventory were refreshed.
This is package deployment, not new-image GPU training qualification. The
independent private serving image/source remains unchanged.

After serving, independent checks passed for all 138 phase-baseline containers,
19 application services, canonical campaign/configuration preservation, exact
billing, CUDA restoration, clear fault fences and zero unresolved actions or
credit holds. The later stopped training-package replacement adds one container
and preserves the old one. Final deployment evidence records the precise
authorized differences separately. GPU 0's resident research start epoch is
unchanged; GPU 4's original Story service is restored and the private cell is
stopped. The inactive private loopback proxy was removed using its exact owned
process identity.

The [final independent audit](../../artifacts/verification/ltx-private-production-20261218/final-deployment.json)
passed 17 canonical/runtime checks and 17 container checks. Current preparation
inventory bindings were revalidated; independent comparison with an earlier
inventory byte snapshot was unavailable. The root refresh receipt separately
records byte equivalence. After the browser observation, the wallet remained
50,415 available and zero held, with no new jobs, charges or grants.

The first batch's earlier whole-host discrepancy remains disclosed: 124 of its
125 original containers remained, with one unrelated Gemma container absent and
no attributable deletion event. The newer phase's preservation result does not
erase that failed historical check.

## Verification and reproducibility

The original combined backend/CPU run recorded 659 passes, three retention
failures and three skips. The three failures reproduced at the prior published
baseline. Correcting an authorized test fixture's safety-policy identifier and
using an explicitly pinned CPU decoder produced four passing retention/decode
cases. Two host-Torch skips were exercised in the exact native image's nine
passing CPU fuser cases. These are separate runs, not one all-green combined
run. Additional checks passed: 17 approval CLI tests, 78 focused funding/backend
tests including 14 new affordability cases, 44 camera scope tests, focused UI
browser cases, the web production build and the final **1,258 web unit tests**.
CPU tests and mocked browser tests do not establish native execution; the
completed GPU pair supplies that separate evidence.

Source, installers, migrations, role files, tests, build recipes and sanitized
receipts are in Git. Private weights, raw datasets, adapters, videos, signing
keys, purpose/rights records and database backups remain separate operator
inputs. Follow the [private comparison setup](../dev/ltx-private-production-evaluation.md)
and [GPU rebuild guide](../dev/GPU_REBUILD.md). Exact historical Docker image
digests identify measured builds; rebuilding on a different stack is not
guaranteed to reproduce image or floating-point bytes.

## Remaining work, in order

1. Obtain independent source/caption/timing decisions for all 24 review windows.
   The [review packet and submission instructions](../dev/kubric-camera-evaluation.md#concrete-human-source-review-packet)
   are ready; zero human review records exist. Reviewers must use their own
   accounts. Agents cannot provide those attestations.
2. Improve and independently qualify the camera metric. Current type/direction
   accuracy remains 35.2% with known intrinsics and 34.8% with assumed intrinsics;
   moving foreground, coordinate conventions, trajectory tracking and missing
   focal-change examples remain unresolved. The input guard fixes isolation,
   not accuracy. This is technical work as well as a human-validation dependency.
3. Freeze a powered cohort, exact finite matrix, update/example limits and
   measured compute/storage ceilings. The current 15-scene test split does not
   establish sufficient release power. Larger evaluation within Kubric needs a
   declared design and overlap audit before any sealed evaluation.
4. Qualify additional adapter/conditioning serving profiles and broader resume
   configurations, then execute every T0–T9 comparison and required combination,
   final seeds and held-out evaluation. Resource probes and this S00 serving
   pair do not complete any matrix row.
5. Complete blinded model comparisons, operational reliability/latency cohorts,
   noncommercial distribution-scope checks and a release or full no-release
   report. Release only if the registered gates pass; do not infer distribution
   permission from weight access alone.
6. Open Multiface, then DL3DV, then FineVideo only after the current stage's
   required work and closure. No later dataset has been downloaded or trained
   during this batch.
