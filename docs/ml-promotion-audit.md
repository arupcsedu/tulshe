# Offline paired promotion evidence

`ml/promotion_audit.py` supplies the sample gate machinery requested in
`docs/tulshe-dev.md` I6 and the quantitative promotion targets. It performs no
generation, networking, decoder invocation, registry mutation, deployment or
live promotion. Every report has `production_eligible:false`. A passing report
is an accounting result under the supplied approved policy, not launch approval.

`assign()` checks a bounded local campaign, randomizes candidate/incumbent order
per reviewed pair, replaces original pair/file names with random public handles,
and signs the public assignment with an operator Ed25519 key. Candidate identity,
pins, original paths, policy and side mapping remain inside AES-256-GCM sealed
operator data. A salted private commitment in the operator signature binds those
exact private values without exposing a two-choice ordering oracle. Knowing the
AES audit key does not permit changing an approved cost, threshold or assignment.
The approved reviewer registry digest is bound too.

Reviewers receive only `assignment.bundle` and the corresponding approved bytes
delivered under its opaque handles. Never give reviewers the operator mapping,
AES key, private signing key or release-identifying filenames. This module does
not supply a review UI or infer whether a person saw information outside that
boundary. Independent operator/reviewer identity, prior approval and actual
human listening remain externally attested facts.

The Python interface is:

```python
assignment = assign(manifest, policy, registry, root=approved_root,
                    key=aes_key_bytes, operator_id=operator_id,
                    operator_key=ed25519_private_key)
report = audit(assignment, observations, safety_observations, registry,
               root=approved_root, key=aes_key_bytes,
               cost_exception=None, now=aware_datetime)
```

The source-owned fixture builder in `ml/test_promotion_audit.py` is a complete
schema example. Its small files are synthetic accounting fixtures, not generated
media, safety results or human reviews. The input shapes are:

- Campaign: schema version1.0.0, profile `synthetic-fixture` or `release-candidate`,
  campaign ID, measured start date, generator principal IDs, exact candidate and
  incumbent pins, planned `pairs` and approved `safety_cases`. Release pins include
  model/release IDs and checkpoint/tokenizer/template/runtime image digests.
- Pair: unique ID, required modality, an exact fixture file reference, and both
  candidate/incumbent attempts. Each attempt binds release and approved workload
  digests, unique execution ID, state, output file reference, measured integer
  elapsed milliseconds/cost minor units, exact currency/cost basis, and supplied
  technical integrity result. Unfinished outcomes remain in the denominator and
  cannot claim completed integrity. Cost includes unsuccessful attempts.
- Policy: explicit approval/date before measured execution; required modalities
  and safety classes; exact workload, currency and cost basis; per-modality
  quality/integrity/latency thresholds; at least one assigned reviewer for every
  planned pair, an explicit subset with at least two separately keyed reviewers,
  and exact safety case IDs per required class. Every declared class/modality
  must be covered. Registry keys use canonical base64 for exact32-byte Ed25519
  key identities; noncanonical padding/pad-bit aliases are rejected.
- Registry: principal ID to public Ed25519 key, roles (`operator`, `reviewer`,
  `safety`, or `generator`), independent flag, kind, and approved modality/class
  scopes. Qualification requires an `independent-human` operator and reviewers;
  safety evaluators may be independently approved automated evaluators. Generator
  IDs and public-key aliases cannot act as their own approvers/reviewers.
- Signed observation: `{signer_id,value,signature}`, signing the canonical
  `packed(value)` bytes. Review values bind assignment ID, opaque pair ID, exact
  fixture and left/right artifact hashes, `blind:true`, paired integer scores1–5
  and completion date. Extra release-identifying fields are rejected. Safety
  values bind assignment, case/class, fixture/artifact hashes, candidate release
  digest, boolean passed/critical-failure outcomes and date.

File references are `{path,sha256}` relative to the explicitly approved root.
Symlinks, escaping paths, changed bytes and files above128MiB fail. The corpus is
bounded at2,000pairs/6,000safety cases; JSON CLI inputs are at most16MiB. Duplicate
fixture hashes, executions, output pairs, case IDs, reviewer keys and replayed or
misbound observations cannot inflate denominators. Signatures certify who made
an observation; they do not manufacture semantic, technical or human truth.
The independent campaign owner must supply actual decoder/quality measurements
and validated identities from their approved evaluation environment.

Gates require at least200 technically comparable, blinded pairs for **each required modality**, at least
300 approved and observed critical cases for **each required safety class**, no
critical failures, every assigned review on every comparable pair, complete
two-reviewer coverage of the explicitly approved subset, and approved
quality/integrity/latency bounds. Per-pair mean ratings have equal aggregate
weight, so doubly reviewed samples cannot inflate the quality denominator.
Planned, comparable and fully reviewed pair counts are reported separately.
Incomplete/invalid artifacts remain technical/cost failures and cannot be
invented as reviewed comparisons. Integrity cannot be
weakened below98%. Reports retain every candidate completed/partial/cancelled/
timed-out/blocked/failed outcome. P95 uses the nearest-rank method over all measured
attempt elapsed times; this sample gate supplies no confidence or SLO claim.

Delivered-unit cost compares each side's total attempt cost divided by its usable
completed outputs. Exact rational cross multiplication enforces the default
candidate≤1.10×incumbent bound and rejects zero baseline/candidate denominators.
An independent human operator may sign an explicitly scoped, unexpired exception
with campaign and both release digests, reason, approval and a decimal maximum
ratio above1.10 and at most2.00. It permits only that declared bound; currency,
cost basis and technical/quality/safety gates still apply. These are supplied
measured costs, never invented vendor tariffs, invoices or production economics.

```sh
.venv/bin/python -m pytest -q ml/test_promotion_audit.py
.venv/bin/python -m ml.promotion_audit assign \
  --root APPROVED_ARTIFACT_ROOT --key-file PRIVATE_AES32_KEY \
  --registry APPROVED_PUBLIC_REGISTRY.json --manifest CAMPAIGN.json \
  --policy APPROVED_POLICY.json --operator-id APPROVER \
  --operator-private-key PRIVATE_ED25519.pem --output PRIVATE_ASSIGNMENT.json
.venv/bin/python -m ml.promotion_audit audit \
  --root APPROVED_ARTIFACT_ROOT --key-file PRIVATE_AES32_KEY \
  --registry APPROVED_PUBLIC_REGISTRY.json --assignment PRIVATE_ASSIGNMENT.json \
  --observations SIGNED_PAIR_REVIEWS.json \
  --safety-observations SIGNED_SAFETY_RECEIPTS.json --output AUDIT.json
```

Outputs are exclusive-create mode0600 and existing files are never replaced.
Audit exits2 when evidence is incomplete, fixture-only or fails a gate; malformed,
tampered or unauthorized data raises an error. Only complete real attestations
under a non-fixture campaign can set `promotion_evidence_qualified:true`.
Synthetic tests always remain unqualified, including when test keys are labeled
as humans. The result does not grant production eligibility or permissions.
