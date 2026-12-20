# Official validation review context

Blank `source_timing` and `source_independence` assignments bound to an
`official_evaluation_import` now include a verified metadata summary. The API
reverifies the canonical manifest, complete JSONL hash, group fingerprints and
the six retained publisher documents. Web output contains publisher URL/SHA
citations and aggregate facts; local paths, clip captions and source pixels are
not exported. The helper is included in the scientific source digest.

For the retained official validation import `de983f6a…`, all 3,200 records across
200 publisher scene groups retain metadata and container clocks of 10 fps and
60 frames. The pinned README states 24 fps. Timestamp samples span 0 through
5.9 seconds; the nominal container duration is 6 seconds. These are distinct
quantities. The summary exposes disagreement counts, timestamp interval ranges,
timing policies, pending-review status and the 3,200 geometry captions still
awaiting independent visual review. It performs no resampling.

The helper opens only retained JSON, JSONL, publisher text and the metadata-only
sealed inventory used by the existing verifier. It does not reopen RGB, pose,
reference assets or a test archive. No source, timing, caption, metric or human
approval is generated. Publisher scene count and fingerprint separation do not
prove semantic or object independence. Independent reviewers must inspect the
bound evidence and submit their own decisions through the existing application.

CPU controls:

```bash
python -B -m pytest -q services/api/test_model_lab_official_review.py services/api/test_model_lab_campaign_assessments.py
```

The tests use explicitly synthetic metadata, exercise the actual blank-target
hook, reject manifest/record/source/clock tampering and assert that the helper
does not depend on source media or pose files. Metadata-only verification of the
retained real validation import is a separate private proof; it grants no human
decision or scientific qualification.
