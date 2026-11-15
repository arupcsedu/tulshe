# Tulshe shared interaction contract

Tulshe keeps one account, workspace, project history and balance across web, SwiftUI and Compose. The design report (14 November 2026), Chapters 1–4, 8 and 10–11, and `docs/tulshe-dev.md` are the product baseline. CPU development routes return explicit deterministic fixtures; engine, provider, storefront and device evidence are separate release gates.

The interface uses warm neutral surfaces, dark text, sage secondary controls and one action accent. Content stays private by default. The first useful journey is connect → choose Texts, Music, Images, Videos or Research → write → choose difficulty and Auto or an explicit model → Create → inspect the result and settlement. One Create action performs the internal quote and submission; there is no quote-review screen or confirmation button. Prices and availability come from the scoped server catalog.

```mermaid
stateDiagram-v2
    [*] --> SignedOut
    SignedOut --> Workspace: verified session
    Workspace --> Draft: choose project and model
    Draft --> Routing: Create
    Routing --> Draft: changed or expired terms shown inline
    Routing --> Queued: unchanged terms and atomic admission
    Queued --> Processing
    Processing --> Validating
    Validating --> Completed
    Processing --> Partial: explicit text stop
    Queued --> Cancelled
    Processing --> Cancelled: authoritative cancellation
    Processing --> Failed
    Completed --> Workspace
```

A disconnected view is a transport condition. The server job continues. A job cursor belongs to one job, replay is monotonic, duplicate events are ignored, and the canonical snapshot recovers a missing replay window. Charge state (`reserved`, `settled`, `released`) remains separate from job state. No client grants a balance following a checkout redirect or native purchase result.

| Requirement | Interaction and recovery | Fixture / verification |
| --- | --- | --- |
| UX-01 | Native system browser/PKCE and secure storage; web HttpOnly cookie and CSRF. Development-only seeded accounts. Session expiry masks content. Preserve authorized drafts. Account export and deletion remain in Account. | `session.json`; web reload/signout; native restoration tests. Live OIDC configuration is gated. |
| UX-02 | Create, Projects, Jobs, Account; workspace switch clears private views before fetching. Empty projects offer one creation action. Object access is rechecked on the server. | Two workspace seeds, viewer role, isolated draft-key checks. |
| UX-03 | Texts/Music/Images/Videos/Research → prompt/files → difficulty and model → Create. Uploads show queued/uploading/scanning/ready/rejected. Only ready assets enter quotes. Edits invalidate quotes. Drafts use account + workspace keys. | Upload API integration; checksum and quarantine server checks; client draft tests. |
| UX-04 | Server capabilities populate the model menu. Disabled options explain unavailable routes; an explicit choice never silently changes. Advanced controls appear only when the catalog declares parameters. | `capabilities.json`; blocked route state. |
| UX-05 | Model/route, maximum credits, cancellation and partial terms appear inline before Create. Auto uses server-authored mode/task/difficulty routing; an explicit model stays pinned. Create internally quotes and submits once. Changed or expired terms stop without admission and update inline; another deliberate Create uses them. An uncertain submission retries its original quote/key. External scope requires inline consent. | `quote.json`; boundary expiry tests, low-credit and idempotency API verification. |
| UX-06 | Job state and settlement are server truth. Live tokens are separate from stage announcements. Stop saves server partial text. Cancellation stays pending until resolved. | `events.json`, `job.json`; cursor/terminal tests; stream and polling fallback. |
| UX-07 | Signed asset links are fetched on demand, renewed after expiry, and revoked content stays unavailable. Preview uses native media controls. Downloads preserve manifest lineage and format. | `asset.json`; FFmpeg fixture manifests; local media browser checks. |
| UX-08 | Claim buttons open the exact server passage, title, URL, dates and digest. Partial coverage and contradictions are explicit. Closing returns focus on web; native modal focus is platform-managed. | `report.json`; citation dialog and frozen-corpus integration. |
| UX-09 | Show available, held, spent and released values independently. Native commerce adapters submit server verification; checkout stays disabled until qualified. | `credits.json`, canonical Purchase/PurchaseList DTOs; server ledger and purchase replay tests. |
| UX-10 | Server permissions govern actions. Viewer/billing-manager creation is disabled. Data export/deletion remain available. Customer content is excluded from training by default. | Viewer seed; server tenant and deletion checks; client privacy controls. |

## Copy and state mapping

| Canonical state | Display copy | Recovery |
| --- | --- | --- |
| queued | In the queue | Leave and return, or cancel. |
| processing | Creating | Continue monitoring; stop text or request cancellation. |
| validating | Checking the result | Wait for a validated artifact. |
| completed | Ready | Inspect, export and view the final charge. |
| partial | Partial result | Read completion limits; export available results. |
| failed | Could not finish | Inspect released funds, retain the draft and check current inline terms. |
| cancelled | Cancelled | Inspect authoritative settlement; start a new version if needed. |
| reconciling | Awaiting provider reconciliation | Recover the original attempt; never resubmit a second vendor operation. |
| stream disconnected | Live updates paused. Recovering from job status. | Poll snapshots without creating another job. |
| quote expired | This price expired. Refresh the inline terms before creating. | Keep the draft; refresh inline terms without automatically submitting. |
| insufficient credits | This workspace has insufficient credits. Your draft is saved. | View balance and approved funding actions. |
| access revoked | Your access to this workspace changed. | Mask private content and choose an authorized workspace. |

## Mode controls and availability

Text, song, speech, effects, draft/quality video and brief/deep research use canonical capability IDs. Current CPU routes validate the pipeline using synthetic text, frozen source-backed reports and genuine local media encoding. They do not prove AI generation quality. Bengali, voice imitation, lip-sync, stems, reference conditioning, unqualified conditioning controls remain unavailable. Timeline export and explicitly selected live research now have declared implementations and disclosures; exact route qualification is still separate. Media output labels identify synthetic codec fixtures. Ordinary user content is excluded from training.

The sellable limits remain server-owned: text token ceilings, song/speech duration, research search/page caps, video dimensions and retention. A different envelope needs a different accepted quote. The client never infers a price from a model name.

## Accessibility and platform parity

Web uses semantic forms, named controls, visible focus, an operative skip link, native dialogs with focus restoration, reduced motion and a 390 px responsive layout. The tested mobile initial screen passes automated WCAG 2 A/AA, 2.1 AA and 2.2 AA rules; this does not replace human screen-reader review. Native views use Dynamic Type/font scaling, platform controls and 48 dp Android/44 pt iOS target conventions. Token updates do not announce every token. Server state, evidence and settlement remain readable without color or animation.

`tokens.json` supplies the shared palette and spacing intent. `client-states.json` records cross-platform state/copy vectors. The generated Swift/Kotlin/TypeScript DTOs and versioned fixtures under `contracts/` own wire values. Platform-specific behavior and unverified release lanes are in `ios.md`, `android.md` and `web.md`.

## One-step Create revision

The user's simplified flow supersedes the original Review → Submit presentation. The task dropdown contains Texts, Music, Images, Videos and Research. Difficulty contains Simple, Standard and Advanced; Standard and Auto are the defaults. `Capabilities.routing.auto_routes` supplies the route for the mode group, task and difficulty; the client never invents model availability, price differences or quality claims. When several levels use one fixture model, show the server limitation. Music defaults to song; explicit speech/effects models keep their exact task.

The inline cap binds capability, model, release, route, price version, routing version, cancellation and partial terms. A single Create action obtains an internal quote and admits it only when those displayed terms match. Changed terms are displayed in the same composer and require another deliberate Create action. No new Review button or quote modal is introduced. A timeout after an attempted admission keeps the same quote and idempotency key; restoring or retrying the attempt never obtains a new chargeable quote. Fields stay locked while an attempted submission is unresolved. External providers are excluded from Auto and require explicit model selection plus inline consent tied to the server provider policy.

Images is a first-class task (`mode_group=image`) with server-selected Auto routing or an explicit compatible model. Declared width, height, fixed step bounds and seed controls use catalog validation; no client invents another image model or price. The current image routes declare text-only inputs, so reference conditioning controls are hidden and existing attachments must be removed before image creation. Each client renders an actual signed image rendition and downloads the original PNG, including dimensions and provenance. FLUX.2-klein-4B and the separately blocked Z-Image-Turbo candidate retain the server's readiness flags; UI checks alone never qualify either model. The provisional staging image credit SKU is server-owned and does not establish production pricing.

The remaining local client journeys are implemented in this revision. Multipart uploads persist one checksum-bound asset identity, reconcile confirmed parts after interruption, renew signed URLs, expose resume/cancel, and complete quarantine validation before use. Metadata and drafts remain user/workspace/project scoped. Current limits come from the catalog:20MiB,5MiB parts and the six supported MIME types; PDF and unqualified reference conditioning stay unavailable.

Project details expose ready assets, originating jobs, rename, reversible archive/restore and saved revisions. The lightweight editor keeps originals unchanged and supports ordered clips, decoded-duration trims, center-cropped canvas presets, fades, captions and a selected master-audio excerpt. Optimistic revision conflicts retain a local draft and offer a server reload. Export fetches the authoritative cap before the Export action, freezes the saved timeline/report snapshot, and uses the ordinary quote/job/settlement path. An uncertain admission retains its quote and key. MP4, WAV, MP3 and HTML appear only through the backend's available export implementation; this source does not claim native playback qualification.

Account controls include workspace creation/switching, invitation acceptance, owner/admin member roles and credit limits, copy/share invitations and revocation, workspace spend/retention/provider/training policy, audit, identity verification, sessions and signout. Sensitive actions stop on `step_up_required`; verification is a separate explicit action, after which the user repeats the intended mutation. `workspace_access_removed` masks private workspace payloads before refreshing authorized memberships. Training is off by default; null retention means the plan default and is omitted from a policy update unless changed. Server last-owner protection remains authoritative.

Configured identity-provider flows use the server's public platform registration and exact redirect, PKCE/state/nonce, code exchange, explicit linking and recent-MFA step-up. Fixture sign-in is shown only in DEBUG/local configuration. An unavailable provider remains disabled. Account recovery uses only the configured identity-provider URL. Session refresh never substitutes for recent authentication.

Billing displays canonical included/purchased balances, holds, plans, itemized usage and purchase states. Store/checkout surfaces are enabled only by server channel and product metadata. Native transactions carry the server owner token and go through canonical verification; clients never grant credits. Restore/requery and platform management are implemented, with expiry/cancellation/refund/reversal read from server truth. Live credentials, storefront policy and sandbox/device evidence remain separate release gates. Reports use the scoped report endpoint and preserve the result on rejection.

Explicit live research discloses `data_handling_terms` before Create, including the question's transfer to English Wikipedia and the captured-summary limitations. The exact disclosure is part of visible-term comparison; a changed disclosure stops admission. Auto research retains the server's frozen-corpus route unless the server separately changes its approved policy.

Declared song `inputs` control optional lyrics and style fields. Blank lyrics is visibly labeled instrumental before Create. Unsupported models retain those saved draft fields and explicitly exclude them from their request; all quote-bound edits invalidate preparation. `Capability.limitation` is visible across clients, including fixed480p video and unqualified local-model constraints. No reference conditioning, lip-sync, or higher-resolution model quality is implied.

See [the acceptance map](acceptance-map.md) for UX-01–UX-10 evidence and native/live-service qualification gaps.


## Notifications, account archives and project copies

The Create flow remains a single action with inline maximum credits. Account export now performs fresh-identity preflight then downloads an authenticated ZIP containing metadata and exact retained original files; native downloads stream to private cache and share through the platform. The server512MiB bound applies. Failed verification leaves the action available to repeat. Project detail offers Copy project using the latest saved revision and displays parent project/revision lineage; copying performs no inference or charge, and original source deletion revokes derivative assets. Research document export now offers HTML, Markdown and PDF through the same5credit quote/job/retry path.

Job notification settings opt in per account/workspace only after both build and server transport qualification. Callbacks bind opaque job links to the expected signed-in account and authorized workspace. Logout masks private work immediately, clears delivered notifications and persists narrowly authorized token revocation for reconnect. Provider bodies contain generic status only. Native push is disabled by default; APNs/FCM credentials and signed-device delivery are unqualified. Detailed gate, transaction and recovery documentation is in `docs/push/README.md`.
