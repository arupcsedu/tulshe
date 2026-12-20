# Perceived camera adherence: bounded method and required inputs

`ltx-perceived-camera-phases-v1` computes the separately named
`perceived_camera_adherence` endpoint. It compares an approved request-phase plan
with at least two independent trained coders' original apparent-camera-effect
observations. It measures perceived adherence; it does not reconstruct physical
camera pose, world geometry, lens parameters or a numerical camera trajectory.
`prompt_adherence` and `temporal_stability` remain separately named, annotation
assisted content endpoints. There is no `primary` or `camera_compliance` alias.

The taxonomy uses explicit view/subject reference frames and allows uncertainty.
CameraBench motivates distinguishing motion types, reference frames and ambiguous
dynamic scenes; its dataset or paper does not qualify this implementation.
[CameraBench primary paper](https://arxiv.org/html/2504.15376v2).

The current scope is an upright-presented, continuous-shot CFR clip, 3–240 frames,
with a pinned integer frame rate from 1–120. The canonical adapter must verify
the actual decoded frame hashes, literal presentation timestamps, original
artifact and geometry against this packet. Each adjacent PTS interval must agree
with the declared frame period within `POLICY.cfr_relative_tolerance`. The final
frame receives exactly one declared frame period; variable-frame-rate clips are
outside this scope and must not be resampled to enter it.

The apparent effects include fixed view, signed pan/tilt/roll, signed lateral and
vertical movement, approach/retreat, uniform image scaling, and a subject-relative
apparent arc. Signs describe the perceived viewpoint, not the opposite drift of
background pixels. `viewer_upright` is relative to the presented clip, with no
inferred ground/world axis. `subject_relative` requires the approved visible
subject/orientation convention in the exact blind subject map. A physical orbit
request cannot automatically establish such an observation. An ambiguous axis,
subject identity, camera/object attribution, reference frame, zoom/dolly or
pan/truck distinction requires an ambiguous observation, not a forced class.
Uniform scale is deliberately not proof of a physical zoom or dolly.

Every plan and every coding must partition the entire frame timeline. A coder
record contains its own training receipt hash, blind-view receipt hash, subject
map hash and original temporal segments. The original-record hash covers
`original_coding(coding)` and contains no request phase plan or other coder's
transcript. Hash-shaped values alone prove none of the stated human facts. The
canonical adapter must authenticate original signatures and bind that blind
record and its custody receipt to the actual artifact, frame bytes and PTS before
the method can be qualified. Subject maps must not reveal requested movement,
model, seed, treatment, predictions or other coders' answers.

All coders must agree on every observed effect, subject and reference frame at
every instant. Unknowns, ambiguous views, occlusion and disagreement cause the
whole camera endpoint to abstain. The result retains the complete timeline and
every original coder record; no unobserved time is removed. Agreement on a cut
is a measured continuous-shot violation with score zero. An exact whole-clip
freeze with a moving camera plan also scores zero. Otherwise, the score is the
literal PTS duration fraction matching the requested phase, multiplied by the
fraction of planned phases with any matching observation in their original
time windows. Reversal and retiming are not aligned away. Numerical agreement
does not prove that an unqualified human observation is true.

`ltx-perceived-camera-study-v1` takes a separate externally approved protocol.
Every numerical threshold is supplied explicitly, including group counts,
coverage/success Wilson lower bounds, error limits and control prescriptions.
No thresholds from the physical camera study are copied as defaults. At least
three independent criterion judges must be globally separate from the operator
and every measurement coder/content observer. Their original records cannot be
copied between judges or replayed across clips. Their approved role is to inspect
the full clip and request while blind to measurement transcripts, predictions,
model/treatment and other judges. The canonical issuer authenticates the real
people, training, signatures, source approvals and these distinct blind views.

The frozen study plan binds original artifacts, packets and references and
separates calibration from assessment by independent scene group. Extra views,
seeds, coders and repeated outputs from the same group do not enlarge the sample
size. All fixed cases, including unknown references and required abstention
controls, remain in group denominators. Mean absolute error is explicitly
conditional on scored groups. Required confounds include object-only motion,
camera/object and foreground ambiguity, reference-frame and zoom/dolly ambiguity,
signed and temporal reversals, freeze, legitimate static footage, illumination,
cuts, occlusion, unknowns and coder disagreement, plus content-binding and defect
controls. Input features and prescribed outcomes are checked; renaming ordinary
clips as controls is insufficient. Independent human/source authentication is
still essential. At least three distinct assessment groups per control are
required, and prework layout feasibility reports whether the retained required
abstentions make the proposed coverage bound unattainable.

The pure library and its synthetic CPU fixtures do not register a protocol,
create humans or reviews, approve sources, fund a cohort, run native generation,
issue certificates, activate a registry or authorize a release. Every computed
assessment keeps qualification and release flags false. A new authenticated
protocol, prospective native qualification collection, independent control and
criterion records, issuer review, and explicit named campaign-primary selection
are prerequisites to any later scientific use. Existing physical-camera
certificates cannot be relabeled as this endpoint.

Campaign power requests use `ltx-cohort-freeze-request-v2` with the exact explicit
`endpoint_protocol` selection and a separate content-addressed
`statistical_protocol` reference. Its raw document has schema
`ltx-perceived-camera-campaign-statistical-protocol-v1`, identifies the perceived
endpoint, confidence/interval, power and design method, and supplies
`endpoint_designs` for all five mathematical endpoint roles. Every role requires
an explicit `expected_mean`, `margin`, and actual paired-score `value_range`.
The implementation supplies no old physical-camera design margins to a new
request. The statistical document's raw SHA must match the new certificate,
request, settings and actual independently approved statistical-design record.
The original current human, cost and resource reviews must bind the new scope
digest containing that selection and document SHA. V2 observations, canonical
measurement units and their source receipts all retain this explicit selection;
their mathematical `primary` role resolves only to the new semantic metric ID.
This design-input validation creates no statistical approval or funding.

Run the original in-memory tests without providers, databases or GPUs:

```sh
python -m pytest -q ml/ltx_lab/test_perceived_camera.py ml/ltx_lab/test_perceived_camera_study.py
```
