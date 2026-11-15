# Tulshe shared interaction contract

Tulshe keeps one account, workspace, project history and balance across web, SwiftUI and Compose. The design report (14 November 2026), Chapters 1–4, 8 and 10–11, and `docs/tulshe-dev.md` are the product baseline. CPU development routes return explicit deterministic fixtures; engine, provider, storefront and device evidence are separate release gates.

The interface uses warm neutral surfaces, dark text, sage secondary controls and one action accent. Content stays private by default. The first useful journey is connect → choose a model → write → review a quote → submit → inspect the result and settlement. Prices and availability come from the scoped server catalog.

```mermaid
stateDiagram-v2
    [*] --> SignedOut
    SignedOut --> Workspace: verified session
    Workspace --> Draft: choose project and model
    Draft --> Review: quote accepted
    Review --> Draft: edit or expiry
    Review --> Queued: idempotent submit and atomic reservation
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
| UX-03 | Model/mode → prompt/files → Review → Submit. Uploads show queued/uploading/scanning/ready/rejected. Only ready assets enter quotes. Edits invalidate quotes. Drafts use account + workspace keys. | Upload API integration; checksum and quarantine server checks; client draft tests. |
| UX-04 | Server capabilities populate the model menu. Disabled options explain unavailable routes; an explicit choice never silently changes. Advanced controls appear only when the catalog declares parameters. | `capabilities.json`; blocked route state. |
| UX-05 | Review shows model/route, maximum credits, funding, expiration, cancellation and partial terms. Same submission key survives timeout. Expiry and insufficient funds preserve the draft. External consent is required before eligible provider exposure. | `quote.json`; boundary expiry tests, low-credit and idempotency API verification. |
| UX-06 | Job state and settlement are server truth. Live tokens are separate from stage announcements. Stop saves server partial text. Cancellation stays pending until resolved. | `events.json`, `job.json`; cursor/terminal tests; stream and polling fallback. |
| UX-07 | Signed asset links are fetched on demand, renewed after expiry, and revoked content stays unavailable. Preview uses native media controls. Downloads preserve manifest lineage and format. | `asset.json`; FFmpeg fixture manifests; local media browser checks. |
| UX-08 | Claim buttons open the exact server passage, title, URL, dates and digest. Partial coverage and contradictions are explicit. Closing returns focus on web; native modal focus is platform-managed. | `report.json`; citation dialog and frozen-corpus integration. |
| UX-09 | Show available, held, spent and released values independently. Native commerce adapters submit server verification; checkout stays disabled until qualified. | `credits.json`, `purchases.json`; server ledger and purchase replay tests. |
| UX-10 | Server permissions govern actions. Viewer/billing-manager creation is disabled. Data export/deletion remain available. Customer content is excluded from training by default. | Viewer seed; server tenant and deletion checks; client privacy controls. |

## Copy and state mapping

| Canonical state | Display copy | Recovery |
| --- | --- | --- |
| queued | In the queue | Leave and return, or cancel. |
| processing | Creating | Continue monitoring; stop text or request cancellation. |
| validating | Checking the result | Wait for a validated artifact. |
| completed | Ready | Inspect, export and view the final charge. |
| partial | Partial result | Read completion limits; export available results. |
| failed | Could not finish | Inspect released funds, retain draft, review a fresh quote. |
| cancelled | Cancelled | Inspect authoritative settlement; start a new version if needed. |
| reconciling | Awaiting provider reconciliation | Recover the original attempt; never resubmit a second vendor operation. |
| stream disconnected | Live updates paused. Recovering from job status. | Poll snapshots without creating another job. |
| quote expired | This quote expired. Review again to refresh it. | Keep editing; request a fresh quote. |
| insufficient credits | This workspace has insufficient credits. Your draft is saved. | View balance and approved funding actions. |
| access revoked | Your access to this workspace changed. | Mask private content and choose an authorized workspace. |

## Mode controls and availability

Text, song, speech, effects, draft/quality video and brief/deep research use canonical capability IDs. Current CPU routes validate the pipeline using synthetic text, frozen source-backed reports and genuine local media encoding. They do not prove AI generation quality. Bengali, voice imitation, lip-sync, stems, reference conditioning, timeline editing, external model transfer and live research controls remain unavailable until exact route qualification. Media output labels identify synthetic codec fixtures. Ordinary user content is excluded from training.

The sellable limits remain server-owned: text token ceilings, song/speech duration, research search/page caps, video dimensions and retention. A different envelope needs a different accepted quote. The client never infers a price from a model name.

## Accessibility and platform parity

Web uses semantic forms, named controls, visible focus, an operative skip link, native dialogs with focus restoration, reduced motion and a 390 px responsive layout. The tested mobile initial screen passes automated WCAG 2 A/AA, 2.1 AA and 2.2 AA rules; this does not replace human screen-reader review. Native views use Dynamic Type/font scaling, platform controls and 48 dp Android/44 pt iOS target conventions. Token updates do not announce every token. Server state, evidence and settlement remain readable without color or animation.

`tokens.json` supplies the shared palette and spacing intent. `client-states.json` records cross-platform state/copy vectors. The generated Swift/Kotlin/TypeScript DTOs and versioned fixtures under `contracts/` own wire values. Platform-specific behavior and unverified release lanes are in `ios.md`, `android.md` and `web.md`.
