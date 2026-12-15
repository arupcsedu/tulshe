# Video reference framing and circular progress — December 14, 2026

Implementation `b548912` is deployed. It adds a circular video progress indicator,
LTX reference-framing checks and scoped updates for earlier concurrent chat jobs.
It does not add a face-identity model or establish improved perceptual quality.

## Why the previous video could lose the intended face and scene

The user's 30-second LTX request completed technically in 36 minutes 54 seconds.
Its accepted image was forwarded correctly, native image conditioning was true,
and its rendered prompt matched the approved prompt. The 768×512/24fps output
passed its existing technical validation. These facts do not establish that the
video matches the desired superhero or facial appearance.

The selected canonical PNG was 1536×2048. The pinned pipeline resizes and
center-crops references: fitting this portrait to 768×512 keeps the middle
1536×1024 source region, about **50%** of the original area. The previous
compatible-copy operation preserved the complete photo, but the later model
crop could remove desired visual material.

The current [native binding](../../services/workers/media/native/story_ltx_binding.py)
passes the image at frame zero with strength 1.0. This is opening-frame latent
conditioning, without a dedicated face-identity embedding. The 30-second stream
uses eight overlapping temporal windows; later windows carry earlier latents.
It also retains one approved prompt throughout. The six-scene proposal is not
executed as six independently controlled native shots; the receipt correctly
reports `scene_plan_prompts_applied:false`.

A practical next workflow is **face photo → edited landscape superhero keyframe
→ user approval → one simple 3–5-second motion sample → longer shots**. A prepared
768×512 starting image avoids this portrait-to-landscape crop. The person,
costume, background and composition should already look right in that image.
Exact facial likeness still requires user judgment; changing the text alone
cannot establish it. LTX's [image-to-video guide](https://docs.ltx.io/open-source-model/usage-guides/image-to-video)
and [prompting guide](https://docs.ltx.io/api-documentation/implementation-guides/prompting-guide/)
describe the starting-frame workflow and continuous-shot prompting.

## Implemented reference checks

The LTX composer explains the actual opening-frame role and shows the expected
crop from published source/target dimensions. The preview is requested only
when the user clicks **Preview opening frame**. Image-load, expiry, account,
workspace, source checksum and unmount guards prevent a stale preview from
approving another draft. Approval binds to the current source/model/duration.

A strongly cropped PNG reference for a video longer than five seconds requires
the loaded preview and explicit crop acceptance before any chat turn, planning,
loading, quote or video admission. JPEG orientation cannot be established from
raw published dimensions alone: the UI labels its preview as an estimate,
recommends an upright metadata-free PNG and requires acceptance for long JPEG
requests. Previously accepted submissions retain their original recovery path.

**Use 5-second motion test** changes the duration only. It preserves the prompt
and does not submit generation; the user should edit a complex brief to one
simple action before sending. A later render uses the existing displayed video
price, currently the same flat engineering charge for supported durations.
No superhero keyframe is generated automatically by this change.

## Circular progress

The circle rotates throughout an active video job, including LTX jobs without
native pass telemetry. Elapsed time is displayed separately and never converted
into a percentage. When actual pass counts exist they drive the display, capped
at 99% while final checks remain. Only authoritative `completed` shows a static
**100%** circle. Failure, cancellation and partial completion stop without 100%.
Reduced-motion settings receive a static accessible indicator.

The old duplicate generic video spinner is suppressed. Earlier active videos
in the visible chat receive bounded read-only status polling even when a newer
response becomes active. Scope/epoch guards discard stale results and merged
snapshots retain canonical progress/state. No polling creates or retries work.

## Verification and preservation

**106 Chromium browser cases**, **1,153 web unit tests**, TypeScript and the
production build passed. The browser counts are 48 chat cases, four dedicated
circular-progress cases and 54 existing Auto/video-guidance cases. New coverage
checks crop blocking before admission, explicit loaded-preview acceptance,
short-test draft-only behavior, stale preview rejection and background video
completion to 100%. Automated mobile/enlarged-text/reduced-motion accessibility
checks pass. Browser API/model receipts are intercepted synthetic fixtures.
The native opt-in tests have updated progress assertions and were discovered,
but were not executed. One earlier fixture declared JPEG while expecting PNG
crop wording; its MIME metadata was corrected before the accepted run.

The running web server returns the updated App, progress/reference components
and CSS. All **18 original service processes** remain alive with their original
identities. Runtime configuration and the existing GPU0 Qwen/GPU4 LTX container
identities, images, configuration and startup epochs are preserved, as is the
user's stash. There was no new native model request, credit charge, main database
write, model activation or restart. The original video was not regenerated.
The existing bundle-size advisory remains. GitHub CI repair/waiting was skipped.

[Sanitized verification](../../artifacts/verification/video-quality-progress-20261214/summary.json)
contains source/evidence hashes. [Running circle](../../artifacts/verification/video-quality-progress-20261214/running.png)
and [completed circle](../../artifacts/verification/video-quality-progress-20261214/completed.png)
use synthetic fixtures and include no private face/video content.

Dedicated identity/reference adapters, independently controlled native shots,
a user-approved hero image and a visually accepted short sample remain separate
quality work. This update improves framing decisions and progress visibility;
it does not claim that exact facial identity has been qualified.
