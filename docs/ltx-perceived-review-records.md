# Original review custody for perceived camera qualification

`services/api/model_lab_perceived_reviews.py` verifies original signatures and
records. It creates no identity, review, training approval, qualification or
admission. A real independent issuer must approve and provision the documents
below. A hash, a configured account or a successful synthetic test does not
establish an independent trained person or a true visual observation.

All records use the schema prefix
`ltx-perceived-camera-metric-qualification-v1`. They live only under the approved
scientific authority's private content-addressed proof root. The registrar reads
`<raw-SHA256>.json` through its existing private-record validator; callers cannot
select arbitrary paths. Human and issuer signature envelopes use the existing
exact `{algorithm: "Ed25519", claims, signature}` contract and independently
approved public-key rosters. Private keys are never supplied in requests.

The approved current issuer profile supplies current campaign/workspace/head,
dataset and method source digest, issuer identity/key, at least three measurement
observer keys, at least three reference judge keys, approved training and
blinding protocol hashes, and validity bounds. Issuer, operator, measurement and
reference roles have separate identities and keys. Every signing human and the
issuer must still have an active authorized workspace membership when verified.
Camera coders and content observers must be different people, including across
the complete cohort; the qualifier checks the global union returned by this
module. Extra accounts or keys do not prove person-level independence.

The external issuer signs an actual `-reviewer-training-protocol` document with
the current scope/source, role-specific exercise IDs, assessment rubric and
validity dates. A separate `-blinding-protocol` signs exact role views, the
camera-coder request-hidden rule, and exclusion of model identity, predictions
and other observations. These are original approved protocol documents, not
`trained: true` or `blind: true` fields.

For each role/person there must be an actual `-original-training-record` with
the approved protocol hash, every prescribed exercise response, trainer identity
and written trainer assessment. The issuer's signed `-reviewer-training`
decision binds that original record, role, current method source and protocol,
completion date and expiry. Training may precede preregistration but cannot
precede the approved training program and must remain current. The module checks
custody; actual competence and honest assessment remain the independent
issuer's responsibility.

For each actual generated artifact the issuer signs a `-blind-subject-map`
binding the original artifact, decode receipt, PTS, frame-hash list and opaque
binding digest, current blinding protocol, opaque subject descriptions and
upright visible-orientation convention. A subject-relative arc additionally
needs an original `-visible-orientation-observation` covering every claimed
frame, with a visible orientation status and written notes. Ambiguous or missing
orientation cannot support an observed arc. Nothing in this map supplies an
inferred world axis or independent physical 3D ground truth.

Each person receives a distinct opaque assignment. Its actual
`-original-blind-material` manifest permits only the encoded clip, literal frame
clock and opaque subject map for a camera coder. Content observers and reference
judges may also receive the request. No role receives model identity, predictions
or another person's observations. The issuer's signed `-blind-view` binds this
original material and assignment to the exact bytes, PTS, map and approved
blinding protocol. Map issuance precedes prepared-view time; the view must be
prepared after the server's original enrollment clock. Authentic issuer custody
and independent inspection of the actual view are necessary: the code does not
infer that a declared display rule was honestly followed from JSON alone.

Every person writes `-original-human-notes`, containing their own role/identity,
exact artifact/decode/PTS/frame-list and opaque binding digests, recorded time
and frame-localized written observations. Notes follow the prepared view and
precede that person's signature. Camera coders additionally provide their own
complete structured temporal coding. Its exact `original_coding(coding)` body
is stored and hashed without the requested phase plan or anybody else's coding.
Content observers instead sign the separate semantic/defect observation packet;
they may inspect the request to identify unprompted defects. These roles cannot
be combined in the same person merely to save review work.

A person's `-human-attestation` signs the current campaign/workspace/head/dataset,
role and person ID, their own original record hash, opaque canonical binding
digest, view/training/note hashes, method source digest and issue time. Camera
body hashes are not full-packet hashes and cannot reveal requested motion or
other coders' answers. The canonical adapter separately verifies the actual
generated asset, frame bytes, geometry and decoded timestamps.

Each of at least three reference judges signs their own original source record
`{case_id, binding_sha256, judgment}` where `judgment` excludes its own
`source_record_sha256`. The signature additionally binds that person's approved
view, training and original notes. Scores/statuses use only the three named
endpoints. A non-ordinary control also needs an independent
`-independent-control-observation` binding the actual case/artifact/clock,
approved control-prescription hash, frame spans and the same judge's original
notes. Another judge's notes cannot be borrowed. The pure study separately
rejects copied/replayed records, checks actual prescribed input features and
outcomes, preserves unknown-case denominators and computes criterion agreement.

The public function contracts are:

```text
authenticate_observations(conn, row, packet, issuer, authority, signatures,
                         *, after, method_source_digest)
    -> {camera_coder_ids, content_observer_ids, evidence_sha256}

signatures = {camera_coders: [signed envelopes],
              content_observers: [signed envelopes]}

authenticate_references(conn, row, case, packet, reference, signatures,
                        issuer, authority, protocol, *, after)
    -> set of reference judge IDs
```

These are internal trusted-source functions; they accept no caller completion
flags, filesystem authority, scientific pass or release decision. The issuer
profile, protocol approvals, original enrollment clock and actual native source
must already be authenticated by the qualifier. CPU tests generate ephemeral
keys and explicitly synthetic records in pytest-owned temporary directories;
they never create production reviews or establish generated-domain qualification.
