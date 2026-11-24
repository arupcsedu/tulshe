# ADR0012 — Two A100s and push-triggered CPU CI

Date:2026-11-23. Status: current local deployment policy.

The user limits this project to two A100s. Earlier four-device deployment and
80-/152-GPU planning scenarios remain dated evidence; they do not authorize
additional cards for the current application. Select physical A1000 and A1004 on
this DGX, retain the display adapter exclusion, and use explicit cold profiles.
Text/research/image models share0 and GPU media/conditioning share4. Their original
memory reservations preclude keeping every runtime resident together. An explicit
switch drains admitted work, blocks new holds, stops the exact owned peer and
checks CUDA drain before loading the selected profile. Foreign allocations and
fault fences are retained. The controller prepares stopped immutable replacements
and preserves original containers for investigation. Legacy launches and dedicated
cache registration enforce the same physical policy.

The GitHub publication target is the user's `arupcsedu` account, with `tulshe` as
the project-name default. Prepare private publication because no application
redistribution license was selected and model/data component rights are separate.
Do not publish weights, runtime keys, local accounts or `.data`. GitHub account
authentication is an external prerequisite; workflow source is included in the
first push so testing begins immediately.

Use GitHub-hosted CPU CI on every branch/tag push and pull request, without path
filters or cancellation of earlier runs. Build an isolated database, Temporal,
object store and media decoder from a clean checkout. Test supported portable
backend/web paths, schemas, migrations and Chromium delivery. Host-specific model
artifacts, physical GPU outputs and actual supplier/store qualification remain
explicitly separate. Do not expose this shared GPU host or production credentials
to untrusted workflow code. Immutable action pins, read-only repository token,
ephemeral fixture credentials and unconditional scoped cleanup preserve this
boundary. Local equivalent CI execution and remote Actions execution are reported
separately; missing GitHub authentication does not constitute a remote CI pass.
