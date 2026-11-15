# ADR 0007: Web backend scope and native conditioning staging profiles

Status: accepted for authorized local implementation and verification.

The current user instruction requires implementing and exercising backend
functionality through the web client. Native iOS/Android SDK, installation,
store and device acceptance remain outside this pass. External service,
permissioned-license, independent human evaluation and physical fleet gates
retain their own evidence requirements.

The price book advances to `price_2026_11_v3`. The coordinator approves 180
provisional local engineering credits for the exact Kandinsky native
audio-conditioned five-second profile and 225 for the exact Wan S2V performer
candidate. These are internal staging tariffs. They do not establish vendor
cost, production pricing or model quality. Both routes require explicit model
selection, a paid local plan, exact healthy runtime pins and validated immutable
sources; neither enters Auto. Wan additionally requires purpose-specific
performer permission and an exact 1024 × 704 reference. An unhealthy or unloaded
candidate cannot receive a purchasable quote even when its tariff is defined.
LTX remains unavailable without its permissioned model/license prerequisites.

The native audio pipeline consumes the accepted audio excerpt during inference.
Its converted/compressed output audio does not preserve the original master
bytes. P2 composition retains that immutable source for export. The earlier
image-conditioned profile uses its reference image and generates separate audio;
its optional editorial master is never described as model conditioning.

GPU1 conditioning shares the `gpu-image` admission pool with FLUX and a common
physical device mutex. GPU4 media uses its own shared device mutex. Model loading
and inference drain CUDA before releasing a device; a drain failure persists a
fence and requires explicit recovery. Automatic rollback must not load a legacy
cell through that fence. Source-only runtime layers, scoped credentials/model
mounts, private networking and stopped exact rollback cells are local deployment
requirements. Runtime readiness and each actual browser generation are separate
evidence records; every profile remains `qualified:false`.
