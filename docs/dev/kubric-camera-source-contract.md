# Camera coordinate source investigation

The pinned AnyView consumer reads the published low-dimensional camera matrices,
inverts camera-to-world poses and constructs rays from positive-focal-length
pinhole intrinsics. Its inspected contract implies optical coordinates: right,
down, forward. See the pinned
[loader](https://github.com/TRI-ML/AnyView-DVS/blob/11b7189e81087017265a72777a409896ea9f4098/anyview/unified.py),
[dataset adapter](https://github.com/TRI-ML/AnyView-DVS/blob/11b7189e81087017265a72777a409896ea9f4098/anyview/kubric_dataset.py)
and [ray construction](https://github.com/TRI-ML/AnyView-DVS/blob/11b7189e81087017265a72777a409896ea9f4098/anyview/cameras.py).

The vendored raw generator uses a perspective matrix with negative vertical
and depth coefficients. Algebraically, its image projection is compatible
with an optical basis change `diag(1, -1, -1)`. Fifteen separate synthetic
matrix/point checks confirm this conditional identity. No downloaded source
was executed. See the pinned
[raw camera implementation](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/data-gen/kubric_custom/kubric/core/cameras.py).

**This does not verify the historical archive conversion.** The dataset
[README](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/README.md)
describes a raw-to-published converter as follow-up work. Its actual source,
revision, transforms and provenance for the authenticated archive remain
unverified. Consumer expectations cannot establish how those bytes were made.

The next qualification must bind that missing transformation and independently
assess background support, world/subject anchors and generated videos with
unknown intrinsics. The existing v4 reports and both preregistered hypotheses
remain unchanged; this investigation selects neither hypothesis. Primary camera
qualification and model/release qualification remain false.

The [source receipt](../../artifacts/verification/ltx-camera-source-contract-20261220.json)
records all seven source URLs, revisions and SHA256 values. This source-only
investigation read no dataset media or archives and exposed no sealed test data.
