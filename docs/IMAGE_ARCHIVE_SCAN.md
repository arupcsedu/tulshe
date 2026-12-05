# Native image archive scan

This tool scans a completed Docker-save or OCI image-layout tar, optionally gzip compressed. It does not extract files, load an image, access Docker, download assets or execute image code. Use Python 3.12 or newer. The release part verifier owns part hashes, reassembly and restore planning; this scanner owns archive structure and bounded payload checks.

```sh
python3 tools/scan_image_archive.py \
  --archive /absolute/private/release/native-images.tar.gz \
  --report /absolute/private/release/image-scan.json
```

The default has no exclusions. For the exact reviewed native release, add
`--reviewed-public-files infra/gpu/rebuild/public-image-files-v1.json`. Its
mandatory sibling `public-image-provenance-v1.json` is read and rehashed too.
An absent, altered, unreviewed, incomplete or stale proof never permits PASS.

The report path must be new. Its parent must belong to the caller and must not be writable by other users; the report is created with mode 0600, fsynced and never overwritten. Input paths through symlinks are refused. The archive is opened read-only without following its final symlink, and its device/inode/size/timestamps and full-byte hash are checked through completion. Output contains no environment values, file snippets, archive member paths, credential values or raw exceptions. A finding identifies a static rule, the outer/inner member ordinals and a SHA-256 of its logical location. Operators can investigate separately in their private environment.

Exit 0 means the closed report has `status: PASS` and `passed: true`. Exit 2 means findings, unsupported format or a scan error. Exit 3 means the report could not be safely created. An archive must not be loaded merely because the scanner started or produced JSON. A release verifier must require PASS, exact scanner source hash, exact report hash, exact input archive hash/size and the complete expected sorted image config IDs, then obtain the operator's separate privacy and redistribution approval.

Supported structure:

- Docker-save `manifest.json` with config JSON and raw `layer.tar`, including layer references under OCI blob paths. Config SHA IDs and every referenced uncompressed rootfs diff ID are recomputed. All tar layers are inspected, including earlier layers whose files a later whiteout deletes.
- OCI 1.0 image layouts, image indexes and manifest lists, with SHA-256 descriptors and raw or gzip-compressed tar layers. Blob hashes, descriptor sizes, media types, image configs and uncompressed diff IDs are joined. Manifests may occur after blobs.
- Optional outer gzip compression is hashed as the original compressed bytes. Layers are processed as streams. A second concatenated tar, nonzero hidden data after tar termination, truncation, unsafe member paths, sparse members, unsupported media and unknown outer payloads are nonPASS. Zstandard layers are deliberately unsupported.

Detection rules flag known home-directory SSH/netrc/AWS/GitHub/Docker/cloud/Kubernetes credential paths, runtime token files, private-key containers/headers, application object/database/key/config paths, and PostgreSQL data directories. Image metadata is checked for literal secret environment variables and fields, known high-confidence token formats, authenticated URLs and literal secret assignments in build history. `*_FILE` and `*_PATH` selectors, empty values, boolean controls and shell variable references do not constitute literal-secret findings; known token/private-key content still triggers independently. Public Python filenames such as `private_key.py` do not imply a private key.

Files with common model-weight extensions at least 64 MiB are flagged. Small package test fixtures have a separately bounded 8 MiB threshold; the scanner does not grant an unlimited fixture-directory exception. Dependencies and model weights mounted at runtime are not expected in these image archives. A finding may be an exact public upstream artifact; it still needs explicit operator review. No wildcard or generic fixture suppression is supported.

The optional reviewed-public manifest binds the whole input archive SHA, exact
relative path, kind, full regular-file SHA/size, code set, and uncompressed layer
diff ID. It permits only private-key marker/path and Git-configuration path
findings; every other finding remains active. It must consume every reviewed
entry. The proof hashes raw anonymous public registry manifest/config bodies,
verifies their chain/config links and platform, then proves exact layer membership.
One separately recorded exact public PyPI source-byte comparison covers the local
WAN source module. That source comparison is the trusted publisher's reviewed
observation; the offline scanner does not claim to redo its network retrieval.

The current metadata has60 public-layer entries and1 public source-file entry.
This includes upstream delimiter constants, CMake templates, a Git template and
already-public upstream image host keys. It includes no operator/user key bytes
or private user files. These public upstream files are not fresh destination
credentials. A zero-byte link is bound by its verified public whole-layer hash,
path and kind; its exact observed target SHA is reported without following it.
If a target changes, the layer diff ID changes and the review no longer applies.

Literal backslashes are valid POSIX Linux layer-name data, such as systemd's
`system-systemd\\x2dcryptsetup.slice`. They are not interpreted as Windows paths.
Outer archive paths remain strict; absolute paths, NUL, POSIX dotdot traversal,
drive prefixes and path/stream bounds are still refused. No file is extracted.

Limits are fixed in the published source and fully recorded in the report: 2 TiB input, 4 TiB decompressed outer tar, 1 TiB per layer, 8 TiB aggregate layer bytes, 100,000 outer entries, 2,000,000 entries per layer/4,000,000 aggregate, 8 MiB per JSON/PAX payload, 128 MiB aggregate JSON, 4 KiB paths, bounded JSON and manifest depth, and at most 10,000 findings. PAX/GNU metadata sizes and recursion are checked before standard-library processing allocates them. Sparse formats are refused before map processing. No layer link is followed. Regular-file private-key content scanning examines only the first 8 KiB, in addition to filename rules. The stream parser validates the unread tar buffer as well as the backing stream and requires complete zero-block termination.

The schema is `gpu-image-archive-scan-v1`. Its exact top-level fields are `schema_version`, `status`, `passed`, `archive_sha256`, `archive_size_bytes`, `compression`, `image_ids`, `scanner_source_sha256`, `format`, `limits`, `statistics`, `findings`, `unsupported`, `errors`, and `scope`. Status is one of PASS, REJECTED, UNSUPPORTED or ERROR. Hash/size may be null on an unreadable or refused input, and such reports never pass. The `scope` explicitly denies privacy/licence approval, extraction and execution. V2 source adds the reviewed manifest SHA and every matched entry's safe hashes/code/kind inside scope; new source bytes must be pinned by the release verifier. The original V1 failure report remains historical evidence.

This is bounded static detection, not a proof that an arbitrary image contains no secret, private data or model bytes. Opaque application files, unrecognized credential formats, content beyond the prefix bound and encrypted payloads require operator review. A new host must still provision model snapshots and fresh credentials/configuration, and must qualify its own GPU/runtime operation. The historical running installation's tokens, keyrings, database and user artifacts do not belong in a release archive.

Synthetic controls:

```sh
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m pytest -q tests/test_image_archive_scanner.py
```

The controls generate only synthetic tar/OCI/gzip fixtures in their own temporary directory. They do not contact Docker, a database, a GPU, a service or the network.
