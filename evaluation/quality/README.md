# Private quality and accessibility review packets

`ml.quality_review` supplies bounded offline evidence custody and human-observation
import. It generates no media, calls no model, network or registry, and never
promotes a release. `quality_qualified` and `production_eligible` remain false.
Its observations record what independently registered people attest; a signature
does not prove that the person listened, used assistive technology or is a native
speaker. Identity, independence, competence and workload approval are external
facts. Do not manufacture reviewer identities, approvals, transcripts or scores.

The provided policy is **unapproved**, and the reviewer registry is **empty and
unapproved**. Keep those tracked templates unchanged. The campaign owner creates
separate private reviewed copies with real public keys and declared scopes.
Existing reviewer identities, prior labels and failed attempts remain intact.
No agent, DOM check, axe result, ASR transcript or model self-judgment becomes a
human observation by changing its label.

## Freeze and deliver a pilot

Create a private manifest with schema `quality-review-v1`, profile
`engineering-pilot` (or explicitly `synthetic-fixture` for tests), a campaign ID,
aware `started_at`, an operator ID, generator IDs and bounded `cases`.
Each case has exactly:

- `id`, `kind` (`visual`, `text`, `listening`, `lyrics`, `dialogue`, `accessibility`,
  `research`), locale (`en-US`, `bn-BD`, `und`), `fixture_sha256` and
  `receipt_sha256`. The owner must check source rights, allowed use, retention
  and that the actual model declares the requested locale. A receipt hash binds
  that supplied approval; it does not authenticate its truth by itself.
- `duration_ms`, closed task IDs and `unit_ids`. Lyrics use predeclared ordered
  section IDs; dialogue uses measurable event IDs; research uses frozen assessment
  IDs. The public packet replaces source case/unit names with opaque handles.
- One to four exact artifacts: `{path,sha256,mime_type,role}`. Paths are relative
  to the explicit approved root; roles are `reference` or `output`. Include an
  approved reference transcript/lyrics/source excerpt as a private reference file
  when needed. The public metadata never embeds those bytes or prompt text.

Task IDs are the allowlist in `ml.quality_review.TASKS`: prompt adherence,
structure/artifact defects, intelligibility/pronunciation/naturalness, section
order, event sync, keyboard/focus/announcements/error recovery/media controls/text
reflow, citation support/material coverage/comparisons/clarity. Raw task text,
model labels and arbitrary release names cannot be hidden in a public task ID.

```sh
.venv/bin/python -m ml.quality_review freeze \
  --manifest /PRIVATE/campaign.json --root /APPROVED/EXACT/ARTIFACTS \
  --policy /PRIVATE/approved-policy.json --reviewers /PRIVATE/approved-reviewers.json \
  --output /PRIVATE/new-frozen-packet
.venv/bin/python -m ml.quality_review export-review \
  --packet /PRIVATE/new-frozen-packet --output /PRIVATE/new-reviewer-delivery
```

Outputs are exclusive-create, files0600/directories0700. Freeze verifies hashes
and stores an operator-only mapping separately. The explicit reviewer export
contains only opaque approved artifact copies, metadata and instructions; it
does not contain the operator mapping, original paths, private signing keys,
model/release identities or embedded prompt text. Deliver that export privately
to authorized reviewers. Never serve the whole operator packet directory or
publish reviewer media/keys in Git. Public reports contain hashes/counts only.
Changing policy, registry or frozen bytes requires a new packet; observations
cannot silently migrate to a replacement.

## Actual signed observations

Reviewer principals use the existing `ml.promotion_audit` public-key registry
shape: canonical Ed25519 `public_key`, roles including `reviewer`, explicit
`kind` (`independent-human` or honestly `test-fixture`), `independent:true`,
`modalities` containing permitted case kinds, and `native_locales` where relevant.
Generator/operator identities and key aliases cannot count as reviewers.
Templates do not create real principals or approve their competence.

An observation contains exactly `schema_version`, `packet_sha256`, opaque
`case_id`, `case_sha256`, aware `completed_at`, explicit boolean outcomes for
every planned `tasks` ID, and task-specific `details`:

- **Assistive technology:** actual AT name/version, browser/version and OS/version;
  every task records focus order and whether its announcement was heard, missing,
  misleading or not applicable. Supported AT names include NVDA, JAWS, VoiceOver,
  TalkBack, Orca and Narrator. Axe/DOM/Playwright is not an AT human observation.
- **Listening:** native-speaker/text-reviewed attestations and actual1–5
  intelligibility, pronunciation and naturalness scores. Bengali needs a registry
  scope for `bn-BD`, an eligible Bengali model and an actual competent native
  reviewer. A Unicode PDF or English speech result does not meet this condition.
- **Lyrics:** explicit native competence plus every planned section's match
  outcome. A matched section requires valid bounded start/end timestamps. An
  omitted line uses `matched:false` with both timestamps `null`; a heard but
  incorrect segment may instead retain both genuine bounded timestamps. A single
  null timestamp is invalid. Omitted lines remain in the planned denominator;
  section ordering counts have their own numerator and denominator. Instrumental
  samples cannot supply lyric-order observations.
- **Dialogue:** native competence plus every planned event's measured audio and
  visual timestamps or explicit `measurable:false` with null timestamps. Offsets
  are aggregated per unique case/event across reviewers before median/P95, so
  repeat judgments cannot inflate event counts. Container timestamps, a cup clip
  or audio-track length alone are not mouth-sync events.
- **Research:** an authorized current capture receipt and every planned unit's
  support, coverage and comparison label, including `unassessed`. This packet is
  custody/attestation, not a replacement for separate claim/fact/citation
  denominators in `services.research.audit`. Freeze requires exact report bytes
  as an output artifact and the capture-receipt JSON as a reference artifact whose
  SHA equals the frozen case's `receipt_sha256`. Signed observations must name
  that same receipt; another syntactically valid hash cannot substitute for it.
- **Visual:** scores for each predeclared task rubric. Automated geometry,
  checksum/full decode or pixel similarity cannot supply aesthetic judgments.
- **Unpaired text:** one exact UTF-8 original model-output file and the approved
  prompt reference file whose hash equals `fixture_sha256`. Signed1–5 relevance,
  factual-support and coherence scores retain unsupported/contradicted/unassessed
  claim annotations bound to exact Unicode-codepoint spans and their hashes.
  No body or prompt is embedded in public exports. A separately registered
  `agent-evaluator` may supply clearly labeled text/research annotations; that
  kind cannot attest actual AT/listening and never fills human coverage. This
  unpaired inventory/rubric does not create a matched baseline or weaken any
  paired promotion gate.

Prepare the observation JSON after the actual task, then sign using the
reviewer's own independently held Ed25519 PEM key:

```sh
.venv/bin/python -m ml.quality_review sign \
  --observation /PRIVATE/actual-observation.json --signer-id REGISTERED_REVIEWER \
  --private-key /REVIEWER/PRIVATE/key.pem --output /PRIVATE/signed-observation.json
.venv/bin/python -m ml.quality_review audit \
  --packet /PRIVATE/new-frozen-packet --observations /PRIVATE/signed-observations-array.json \
  --reviewers /PRIVATE/approved-reviewers.json --policy /PRIVATE/approved-policy.json \
  --output /PRIVATE/new-audit.json
```

The report separates planned, attested and human-covered cases, failed tasks and
timed observations. Empty/unapproved registries remain incomplete. Tests remain
synthetic even if test keys are mislabeled as people. Pilot coverage is not a
release-quality gate and never changes production eligibility.

## Paired release gates and immediate executable work

Use the existing `ml.promotion_audit.assign/audit` (also exposed as
`quality_review.assign_pairs/audit_pairs`) for approved matched candidate/incumbent
campaigns. It retains blinded sides, separately keyed reviewers,200 comparable
pairs per required modality,300 observed critical cases per safety class,
integrity/latency/delivered-cost bounds and explicit failed outcomes. These gates
are unchanged. A tiny review pilot cannot qualify them.

Existing own native PNGs,10s instrumental PCM and non-dialogue HD clips can supply
hash/geometry/duration/PCM technical diagnostics and an explicitly undersized
review pilot now. Fresh same-prompt/seed/control baseline pairs are needed for
fair adapter comparisons. New eligible lyrical speech/song and dialogue-event
clips are needed for lyric ordering, speech WER and mouth sync. Human-approved
reference transcripts and a frozen normalization policy are required for true
WER; independent ASR is only a proposed transcript until reviewed.

Research capture retention still applies. Previously disposed private capture
copies cannot be reconstructed from aggregate metrics; use authorized current
report/source exports or a newly frozen unseen cohort. Same-set retrieval
regressions are not unseen benchmarks or human source-support qualification.

Automated web evidence should cover logged-out/signed-in composer, unavailable
models, loaded Staff training, media playback controls, citation focus return,
error/recovery states, narrow layouts,200% text and reduced motion. Actual
screen-reader tasks remain separately attested. Automated DOM/axe scans do not
certify WCAG conformance, native VoiceOver/TalkBack or real mobile acceptance.

```sh
.venv/bin/python -B -m pytest -q ml/test_quality_review.py
```

These unit tests create original valid synthetic PNG/PCM/JSON bytes and test
custody/signatures/coverage only. They are separate from actual native outputs,
authenticated human observations and browser accessibility runs.
