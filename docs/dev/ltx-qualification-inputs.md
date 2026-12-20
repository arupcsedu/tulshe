# Inputs needed before Kubric experiments

The dashboard separates executable engineering software from qualified
measurements, independent approvals, funding and scientific experiments. A
passing code test does not provide any of those approvals.

Use **Qualification dependencies** to inspect current canonical records and
download an unsigned handoff. This read-only view starts no work and exports no
credential values. See the [intake runbook](../runbooks/ltx-dependency-intake.md).
The user confirmed on December 20 that independent review/issuer, moderation and
finance/compute approval inputs have not yet been provisioned.

## Independent people and evidence

Three independent current workspace reviewers must inspect the existing source
packet and submit their own source/caption/camera/timing decisions. The campaign
operator cannot review their own work. Each reviewer signs in to their own
account; a blank packet, uploaded file or assigned review is not a submission.
Unresolved objections remain blockers. Source independence and timing design
assignments are separate from the clip packet and later blinded quality review.

The new annotation-assisted camera, prompt and temporal methods also need a
separate, prospectively registered qualification cohort. Provision an approved
external applicability issuer, measurement observers and at least three distinct
reference judges, with current workspace memberships and separate public keys.
The operator and these roles cannot be substituted for one another. Only public
keys belong in the approved profile; keep each person's private signing key
under their control. The profile environment names are
`TULSHE_MODEL_LAB_GROUNDED_ISSUER_FILE` and its `_SHA256` companion.

Observers must inspect the actual generated frames. Camera recovery needs
verified noncoplanar static world points matched to those same frames; inherited
Kubric coordinates alone do not establish those correspondences in LTX output.
Prompt observations bind attributes, counts, actions and relations to the same
actor. Temporal observations identify localized defects and their timing.
Missing or ambiguous evidence makes an endpoint abstain. Numerical controls are
engineering tests, not human judgments or real-domain qualification.

Ordinary 2D LTX video does not itself supply independently known 3D geometry.
Human reviewers typing coordinates, copying source Kubric poses, or reconstructing
the same clip cannot establish that missing ground truth. Without an independent
same-generated-scene static-world reference, this geometric camera endpoint
remains unavailable. The separately implemented `perceived_camera_adherence`
method measures apparent cinematic motion, with its own prospective protocol,
blind trained measurement coders and independent criterion judges. It requires
separate qualification and explicit campaign endpoint selection. Existing
physical certificates cannot select it. See the
[method](../ltx-perceived-camera-method.md) and
[original human record requirements](../ltx-perceived-review-records.md).
Its private issuer profile uses `TULSHE_MODEL_LAB_PERCEIVED_ISSUER_FILE` and its
`_SHA256` companion. Numerical bounds, margins and effect assumptions must be
independently approved for this endpoint; no legacy physical thresholds are
silently inherited.

The protocol freezes the method source, numerical runtime, applicability,
original parent IDs and independent source groups before generation. Its finite
group reservations cannot be renamed into a training, tuning or final cohort.
The existing exposed diagnostic scenes and retained engineering videos are not
fresh qualification data. Three judges, multiple views and multiple seeds do
not create three independent scenes.

## The two engineering bootstrap grants

The dashboard's **Engineering calibration operations** panel accepts opaque
approved grant IDs. It accepts no local path, prompt, credential or approval
flag. Catalogs are private operator configuration:

- `TULSHE_MODEL_LAB_COMPARISON_BOOTSTRAP_CATALOG_FILE` selects the original
  training and comparison grants. See the
  [comparison runbook](../runbooks/ltx-comparison-engineering-bootstrap.md).
- `TULSHE_MODEL_LAB_CRITICAL_BOOTSTRAP_CATALOG_FILE` selects a protected original
  critical-case grant. See the
  [critical-case runbook](ltx-whole-critical-engineering-bootstrap.md).

Qualification data acquisition has a finite staged enrollment grant:
`TULSHE_MODEL_LAB_QUALIFICATION_ENROLLMENT_CATALOG_FILE`. See the
[enrollment runbook](../runbooks/ltx-qualification-native-enrollment.md). The
protocol reserves independent source groups before generation; each real queued
parent is bound to its frozen slots before any agent or native job. Only one
parent is active at a time. This preserves the ordinary 16-pair approval limit
and does not require an already qualified metric. Generating the cohort issues
no metric certificate. A physical-method count example with 30 calibration and
80 assessment groups reserves 110 validation groups and leaves at most 90 for
tuning; it is not an observed or funded cohort. The perceived method has its own
mandatory uncertainty controls and feasibility calculation. Its actual group
count and coverage bounds require an independently justified protocol before
reservation; physical-method examples cannot supply those approvals.

The explicit baseline-only engineering control produces one original base
output under a finite grant, with no candidate alias or LoRA application.
Mechanical adapter controls have their own prospective scope and cannot issue
a metric certificate or count as a scientific comparison. See the
[canonical-input runbook](../runbooks/ltx-canonical-evaluation-inputs.md).

The optional consumer is disabled by default. After actual approved inputs,
source pins, current authority and resource availability are in place, the
operator configures `TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED=1` and starts
`python tools/dev-services.py start model-lab-engineering`. The consumer claims
only original pending work. An interrupted or uncertain operation has status
recovery rather than an automatic replacement execution.

A comparison needs its exact supported training profile and prospective plan,
an unused native namespace, approved validation import and budget request, a
complete grid, retained original outputs and sufficient finite credits, storage
and wall time. A partial grid cannot qualify a full-grid budget. A separate
finite service grant may outlive the initial browser session; it never renews
that session or step-up and still respects revocation, cancellation and current
source/head/owner/license checks. Retention must cover the complete grant.

A critical case needs an approved original case/body/inventory, a matching
retained supported candidate and runtime, the exact qualified moderation binding
and bounded resources. A qualified input denial does not generate video and
does not measure the all-allowed case workload. A single engineering case does
not satisfy the independent 300-case final safety requirement.

## Qualified moderation and actual operating costs

Provision the approved moderation endpoint and local token file through
`TULSHE_SAFETY_URL` and `TULSHE_SAFETY_TOKEN_FILE`, with required mode and the
approved policy/scanner release. Also provision the scoped
`TULSHE_MODEL_LAB_SAFETY_PROFILE`. The actual provider must report the matching
qualified readiness and return authentic input/output decisions. Development
mode, a mock endpoint and manually supplied allow flags do not qualify it.
Never paste tokens into the dashboard or commit these files.

Operating cost requires an approved finance issuer at
`TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE`, a valid signed pricing record and
actual invoice/usage exports bound to original measured operations. The
implemented issuer accepts `metered_gpu_allocation_invoice_v1` and
`metered_provider_usage_invoice_v1`. GPU allocation/reservation time, model wall
time, kernel activity, credits and USD each retain their separate meanings.
Public price estimates or a credit balance are not an actual operating-cost
record or funding approval.

## Cohort and funding decision

Provision `TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE` from the reviewed full budget
before freeze/admission. Its default 100,000-credit ceiling cannot fit the
minimum final protocol: 200 matched pairs, 300 worst-case native safety cases,
their nine-call parent waves and sixteen outer calls reserve at least 247,820
credits at the current pinned quote. Validation, reliability, calibration and
larger cohorts add work. The existing finite caps profile supports larger
reviewed ceilings; it supplies no credits or funding approval. Its hash is
pinned by an active run, so changing it mid-run stops that run. Preserve the
actual signed matrix, final earmark, whole-campaign budget and cumulative
reservation checks.

Use **Cohort and budget planning preview** to explore counts and explicitly
hypothetical scene-level variances. With 200 validation groups, 200 final groups,
one view and one seed, 368 reliability pairs and 300 safety cases, the current
count policy enumerates 11,200 validation video requests and a 4,089,260-credit
quote floor. Actual USD cost and complete wall time remain unknown until the
required calibration evidence exists.

Assuming a primary difference variance of 0.09, a true mean gain of 0.10 and a
required lower bound above 0.05, the conditional normal approximation requires
283 independent groups for 80% power, or 379 for 90%. Both exceed the present
200-group final publisher inventory. Those are assumptions, not observed
variance or established power. All other endpoints and joint power still need
independent statistical justification. Additional views do not repair an
insufficient number of independent scenes.

The present scoring adapter supports canonical two-variant private pairs.
Baseline-only controls, safety cases and broader final-held-out inputs still
need separately implemented and qualified adapters. The paired certificate
cannot freeze a full campaign matrix or authorize scientific spending.

Only after complete adapter coverage, independent source/method/design reviews, authentic calibration,
qualified moderation and explicit full funding can the current cohort and
matrix be frozen and T0–T9 admitted. The 30 comparisons, final training seeds,
held-out evaluation, blinded output review and release/no-release decision
remain downstream. Multiface, DL3DV and FineVideo stay locked until Kubric has a
verified release or a complete no-release report.
