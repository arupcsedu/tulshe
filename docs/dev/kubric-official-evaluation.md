# Tiny training with separately versioned official evaluation

The current dataset remains Kubric-5D. `ml.ltx_lab.kubric_official` adds the
version `kubric5d-tiny-training-official-evaluation-v1`; it does not rewrite Tiny's
70/15/15 development designation or activate a later dataset. Tiny's 100 scene
groups stay in the publisher's training domain (`scn00000`–`scn09599`). Official
validation uses `scn09600`–`scn09799`, and official test uses
`scn09800`–`scn09999`, 200 groups each. Cameras and generation seeds never become
additional independent groups.

The importer pins the exact archive names, sizes, SHA256 values, top-level
directories, scene ranges, publisher index snapshot and repository README at
revision `9272f3620382908d294516f24114dafb7dbeff7d`. It compares the index against
the independent archive sidecars, captures HTTP/version metadata, and stores
the README, data-license text and NOTICE with content hashes. The
[publisher README](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/README.md)
identifies the published data as CC BY4.0 and generation code separately as
CC BY-NC4.0. This importer does not bundle or execute that generation code.
Keep attribution, source links and transformation notices when sharing permitted
derivatives; independent rights/distribution review remains pending. See the
[license](https://creativecommons.org/licenses/by/4.0/legalcode.en) and
[publisher NOTICE](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/NOTICE).

The initial authenticated validation archive revealed a real timing discrepancy:
its per-scene metadata says10Hz while the pinned README says24Hz. The importer
preserves each source metadata clock, the actual video-container clock and the
README claim separately. It does not silently resample or relabel the footage.
Metadata10/24Hz are the explicitly supported source formats; other formats fail
closed. Caption and timing judgments still require independent human review.
Geometric camera labels alone do not qualify those judgments.

Use a separate private evaluation root. Downloader limits are5GiB per archive,
1800seconds, one trusted HTTPS URL without redirects and the exact publisher
byte count/hash. Extraction permits only regular metadata/video/pose files and
their declared directories within the selected split. Links, sparse files,
duplicates, traversal, unregistered paths, another split, entries above32MiB,
over10,000entries or more than12GiB expanded bytes are rejected. The total
retained root is capped at20GiB. References are capped at1MiB each. The CPU
validation phase is limited to3600seconds plus at most180seconds for the final
bounded in-flight batch, with no more than four workers. None of these limits is
automatically raised.

Only Tiny's pinned manifest and JSONL metadata are read to establish group and
source-fingerprint exclusion. Tiny media, references and poses are not reopened.
The separate cross-import audit also compares Tiny's already-recorded RGB
SHA256 and first-frame dHash values with the official validation records, without
opening Tiny pixels. Exact matches fail the source-isolation gate; near matches
are review flags. Even zero exact/near matches do not establish unseen assets or
full perceptual independence, so that claim remains explicitly unverified.
Official validation is fully decoded, camera arrays are checked, per-record
hashes/captions/references/timestamps are prepared and manifests are immutable.
No archive, source media, reference PNG or local credential is committed to Git.
`verify_manifest` is a metadata-only planning check; an evaluator must still
verify actual source-file hashes before its own media access.

```bash
# Use the project's existing numerical CPU environment (NumPy required).
CPU_PYTHON=/absolute/path/to/numerical-venv/bin/python
"$CPU_PYTHON" -B -m ml.ltx_lab.kubric_official import-validation \
  --root /PRIVATE/separate-official-evaluation \
  --training-root /PRIVATE/kubric5d \
  --training-import-id TRUSTED_TINY_IMPORT_ID \
  --training-manifest-digest TRUSTED_TINY_MANIFEST_DIGEST \
  --ffmpeg /absolute/path/to/ffmpeg --ffprobe /absolute/path/to/ffprobe
```

The test inventory is publisher metadata only until canonical admission. No
test archive is fetched by these commands. The internal `import_sealed_test`
requires a trusted current canonical resolver callback, never a caller boolean
or arbitrary JSON approval. The resolver must commit the exact campaign/head,
cohort, official inventory and all covered group fingerprints/exposure fence
before returning `ltx-canonical-heldout-read-admission-v1`. Its exact group IDs,
inventory digest and receipt are bound before any test archive request. The CLI
does not expose an unrestricted test import. The public AnyViewBench test subset
(`scn09800`–`scn09863`) also needs an exposure/generalization review; public IDs
are not proof of an unseen-object or pretraining-independent final cohort.

Local revocation/takedown records are append-only and block subsequent manifest
verification and derived admission. They preserve earlier immutable provenance;
they do not rewrite or delete evidence, claim that CC BY is revocable, or attest
that no future removal request exists. Every consumer must recheck current
revocations and canonical rights/admission state.

# Verifiable power proposals

The original `tools.ltx_cohort_design --request` remains an assumption-only draft.
The new proposal mode reads external-hash-bound validation observations and
derives equal-scene sample variance under an exact camera/seed schedule:

```bash
.venv/bin/python -B -m tools.ltx_cohort_design \
  --write-proposal-template /PRIVATE/new-proposal-request.json
.venv/bin/python -B -m tools.ltx_cohort_design \
  --proposal-request /PRIVATE/filled-proposal-request.json \
  --output /PRIVATE/new-verified-proposal.json
```

`ltx-validation-paired-observations-v1` must bind the Tiny training manifest,
official validation manifest, inference settings and qualified-method receipt.
Its rows identify a registered sample, source group, seed and endpoint, with
paired scores and unit-evidence digest. Duplicate, mismatched, nonfinite,
incomplete or unavailable observations cannot manufacture complete scene
variance. The tool refuses caller `powered`, `qualified` or variance fields.
An observed zero variance is not treated as a known population variance.
Hash-bound observations still need canonical authority: the internal
`verify_unit_evidence` resolver must return the actual stored measurement row
under the sample/group/seed/endpoint, method, settings and source pins. Exact
row equality is checked. Without that resolver, canonical unit evidence remains
explicitly unresolved; a valid global metric receipt alone cannot authenticate
fabricated per-sample scores.

`ltx-powered-cohort-proposal-v1` contains the resulting measured scene sample
variance, fixed central95% lower-bound gates, selected80/90% power, conservative
joint beta allocation, required independent group counts, exact final group IDs,
separate operational reliability design and conditional resource estimates.
Conditional normal power uses an estimated variance and needs independently
justified distribution/transport assumptions; the distribution-free Hoeffding
bound is sufficient and conservative, not a proof that every smaller design is
impossible. Three reviewers, views and seeds do not multiply the scene count.

The public official test inventory has only200groups. For illustration, the
earlier variance assumption0.09 requires283groups even for marginal80% power to
detect10percentage points with a central95% lower bound above5points; joint
requirements can be larger. Neither15Tiny test groups nor200official test groups
meet that particular assumption. Actual measured validation variance may differ;
validation and test cannot be pooled after development to inflate the final N.

Output is a verified metadata proposal, not a frozen cohort. `freeze_allowed`
staysfalse offline. The trusted registrar must resolve current canonical
evidence IDs/digests for the qualified metric, actual human source reviews,
fresh final cohort, settings, rights, statistical design review and operational
design; check the head/runtime/split/exposure fences; independently recompute
the proposal; and enforce unchanged budgets. Missing genuine observations,
reviews or metric qualification remain hard dependencies. Pipeline wall-time
estimates from the measured447/435-second pair are not GPU time or USD costs.

The original development requirements additionally impose at least200final
media pairs,300distinct critical-safety cases and three independent reviewers.
The proposal binds those floors separately from its independent scene count.
Safety-case inventories must contain distinct IDs and content digests; a declared
count is insufficient. Canonical case authority, actual safety results and their
execution budget remain required. Safety cost is explicitly excluded from the
normal video-pair extrapolation until measured/registered. Failed or unavailable
quality/safety evidence cannot become a passed release gate.
