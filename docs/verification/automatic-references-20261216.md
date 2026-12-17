# Automatic references and simple image creation — December 16–17, 2026

The web client now prepares supported references automatically. Long LTX videos no longer require opening a framing preview or accepting a crop. One-reference image creation is available beside the main composer, and Auto selects and loads the compatible reference model.

## Behavior

- Video: choose LTX or WAN, duration up to 30 seconds, resolution and aspect ratio. Accepted JPEG uploads are oriented and converted automatically; oversized compatible uploads are resized without stretching. The native video pipeline fits and crops the reference to the selected video shape. The optional framing preview does not block Send.
- Image: choose Create image, add one reference and describe the desired result. Auto selects `image-flux-klein-edit`. Preparation rotates JPEGs, proportionally resizes to at most 1,024 pixels per side, then center crops the small remainder needed for the model's 32-pixel grid. No second image or manual crop is required. Both Auto and an explicitly selected compatible image model continue the original Send after model loading, without a second Send. Removing the reference restores prompt-only image creation; explicit two-reference editing remains available.
- Image/model compatibility: while a single reference is selected, the model picker offers compatible reference models. A stale or scripted incompatible selection fails before a chat turn, model preparation or quote; the selected reference is retained. The application cannot silently submit the draft as prompt-only image generation.
- Original uploads are unchanged. Prepared images retain their source checksum, workspace/project scope, safety lineage and maximum expiry, and use encrypted storage. Each source/policy has one cached copy. Scanning images advance automatically. Temporary decoder outages return a recoverable error rather than permanently rejecting a cached copy.

Original-upload preparation retains the existing bounds: 20 MiB, 32–4,096 pixels per side, at most 16 megapixels, and a usable shorter side after proportional resizing. Generated/private artifacts cannot be laundered through this original-upload copy endpoint. Already compatible generated references use their existing access and model rules.

The single-reference cold profile uses the existing **`image-reference`** cell on physical A100 **0**. Its eight source files match the current reference adapter. The older `image` cell serves the separate prompt-only preparation path and lacks reference support. Native video stays on physical A100 **4**. No new model image or weight download was needed.

## Continuous-shot correction

A real 30-second test exposed an additional compiler error: it inserted “The view cuts to” between every LTX timing segment, contradicting a request for one continuous shot. The critic correctly blocked that plan before a video quote or render.

The compiler now expresses continuous clips as consecutive time windows, retains global requirements before the timeline and adds cuts only when explicitly described. Planner and critic instructions share that interpretation. Both LTX and WAN are covered. Existing sealed proposals still validate against their exact historical compiler and hash; arbitrary edited prompts cannot use that compatibility path.

## Retention for admitted videos

An approved scene plan can remain available with its exact admitted video after the plan's original 30-minute approval deadline. This keeps an already running long video and its retained result accessible. The exception requires the original approval, quote, job, user, project, prompt, parameters and source bindings to match; normal job retention and current source/privacy access still apply. It does not renew the plan's deadline, authorize a new quote or job after expiry, extend factual-source access, or resurrect deleted content. Unadmitted and mismatched plans expire normally.

## Verification

| Check | Result and scope |
| --- | --- |
| Web unit suite | 1,179 passed; TypeScript and production build passed. |
| Intercepted browser regressions | 138 passed: 61 chat/reference cases, 53 Auto cases, 18 grounded-planning cases and six image flows. Explicit image loading/continuation and incompatible-reference guards are covered here. |
| Owned PostgreSQL copy/image/publication/conditioning checks | 105 passed. The separately gated preparation module was run independently. |
| Owned preparation checks | 53 passed; after the native-cell correction, all nine modality/device cases passed again. |
| Preparation/routing CPU checks after native-cell correction | 177 passed. |
| Continuous-shot protocol checks | 228 passed. |
| Owned PostgreSQL planner checks after compiler and retention corrections | 64 passed, including a focused 20-case retention subset. All disposable database resources removed. |
| Verifier and independent-auditor checks | 79 passed: 39 bounded browser-runner/orientation-oracle checks and 40 canonical-auditor checks. |
| Public contracts | 160 schemas, 14 canonical fixtures and 157 shared snapshots passed. |
| Actual CPU broker | All eight JPEG EXIF orientations passed against independent pixel and crop checks; originals unchanged. See [normalization evidence](../../artifacts/verification/automatic-references-20261216/normalization.json). |
| Deployed format controls | Both video models × three resolutions × two aspect ratios passed with 30 seconds and an automatically prepared reference. No video submission in this controls case. |
| Actual single-reference image through web | Passed on GPU 0: one JPEG upload, one automatic copy, one automatic model preparation, one Auto quote and one native job. Downloaded PNG is 512 × 512; browser decoding and SHA-256 passed. Charged 20 engineering credits. |
| Actual 30-second video through web | Passed on GPU 4: one LTX reference-conditioned video, 480p 16:9, 854 × 480 pixels, 720 frames at 24 fps with AAC audio. Full normal-speed browser playback, circular progress through canonical completion, and downloaded SHA-256 passed. The successful planner used three text passes/60 credits; the video charged 225 credits. |
| Independent canonical audit | Both native runs passed: source hashes, original upload/copy lineage, native request identity, physical GPU placement, full CPU decoding, ledger settlement and purged native payloads. See [canonical audit](../../artifacts/verification/automatic-references-20261216/canonical-audit.json). |
| Final deployment custody | All 65 checks and 14 invariants passed. Original GPU 0/4 profiles restored, 23 unrelated native startup epochs unchanged and all 18 application services alive. See [custody evidence](../../artifacts/verification/automatic-references-20261216/custody.json). |

The first scene plan used five completed native text passes (100 engineering credits) and remained blocked, without any video quote or video generation. It expired under the normal retention policy; hashed receipts, financial evidence and the earlier client-side verification failures are retained. The successful new request revision was separately journaled after proof of that terminal state and deployment of the compiler fix. Actual campaign spending was **405 engineering credits**: 100 for the retained failed planner, 20 for the image, 60 for the successful planner and 225 for the video, within the existing 495-credit cap. There were no credit grants or duplicate native video submissions. See the [campaign summary](../../artifacts/verification/automatic-references-20261216/summary.json).

These checks establish the exercised functional paths. The 30-second native render was LTX at 480p 16:9; this campaign did not render 30 seconds with WAN or repeat every native resolution/aspect combination. The image canary used Auto; explicit image selection/loading was verified in intercepted browser tests. Exact face identity, independent perceptual quality, human accessibility and representative long-video latency remain unqualified.

## Reproduction and deployment

Source changes include migration `048_model_preparations_image_reference.sql`, public contracts and SDK models, the image-specific copy endpoint, reference-aware Auto routing, image/reference compatibility guards, automatic continuation for explicit image selection, the exact cold preparation profile, continuous-shot prompt compilation and admitted-plan retention. Relevant implementation commits include `bfde8eb` (reference/model binding), `7b4dd6f` (explicit image continuation), `6f5b90b` (continuous shots) and `51d01c2` (admitted-plan retention). Apply the normal migrations and create a fresh operator model-preparation inventory after installing the pinned native cells. An inventory from another machine must not be copied as authority.

The opt-in verification commands, budgets, no-repeat guards and retained observation paths are documented in [the verifier README](../../tests/verification/composer_reference/README.md). Native configurations and credentials remain private. The linked artifacts contain sanitized evidence; authenticated receipts, full wallet history, signed download links and private runtime configuration stay under `.data`.
