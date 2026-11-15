# Locale listening and performer qualification

`services/workers/media/evaluation/fixtures.json` is a versioned CC0-1.0 corpus of
seven original synthetic English/Bengali speech and lyric texts. Each text has a
SHA-256, explicit evaluation-only purpose and provenance. It contains no speaker
recordings, reference portraits, customer prompts, provider output or training
permission. Bengali text review is pending. These texts do not establish native
quality or enable Bengali generation; current stock speech remains English only.

`audit.ticket()` rejects a locale absent from the exact model capability before
calling any decoder. For an approved locale it fully decodes a bounded supplied
artifact and binds its bytes, fixture text, manifest and model/checkpoint/tokenizer/
template/runtime pins into an immutable review ticket. Retain tickets and artifacts
in the approved private evaluation boundary. Never put reviewer private keys,
personal data or performer references into repository evidence.

Before release, the evaluation owner must approve a versioned policy: required
locales, minimum independent artifacts/reviewers and minimum mean scores for
intelligibility, pronunciation, lyric/text order and naturalness. Sample selection
must precede generation. Two or more separately identified native speakers review
the exact bytes blind to candidate/incumbent identity; keep failed and cancelled
samples in the denominator. Record the spoken/lyric omission, wrong-order and
pronunciation observations, disagreements and adjudication. A revised text or
artifact requires a new ticket and new signatures.

Each reviewer signs the canonical observation JSON with their Ed25519 key.
Observations bind ticket SHA-256, artifact SHA-256, locale, native-speaker/text
approval and every one-to-five score. The independent reviewer registry contains
only public keys, approved native locales and reviewer type. The registry and
release policy require independent operator approval. Synthetic test reviewers
cannot qualify quality. Missing locales, undersized samples, duplicate reviewers,
changed fixtures and invalid signatures fail or remain unqualified.

```sh
.venv/bin/python -m pytest services/workers/media/evaluation -q
.venv/bin/python -m services.workers.media.evaluation.audit \
  --manifest services/workers/media/evaluation/fixtures.json \
  --tickets APPROVED_TICKETS.json --observations SIGNED_OBSERVATIONS.json \
  --reviewers APPROVED_PUBLIC_REVIEWERS.json --policy APPROVED_POLICY.json \
  --output LOCAL_AUDIT.json
```

The report measures signed observations under the supplied approved policy. It
cannot independently prove a person's native-speaker status, replace listening,
confer production readiness or establish a benchmark from synthetic annotations.
No human observation or Bengali quality pass is claimed in the repository.

Performer/lip-sync evaluation is a separate campaign. First obtain subject-specific
reference/voice/likeness and purpose consent through the conditioned-asset boundary.
Use the unchanged master excerpt and retain its exact SHA/offset. Native reviewers
mark audible phoneme and visible mouth-event times near the beginning, middle and
end, assess lyric order, identify drift/cuts and retain all rejected clips. Report
signed paired timestamps, median/P95/maximum absolute offset, decode/packaging
yield and sample counts under a preapproved timing threshold. Independent frame
inspection and subject-permission evidence are required before exposing the route.
The listening-score tool does not silently turn a valid WAV into a lip-sync pass.
