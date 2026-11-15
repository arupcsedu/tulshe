# C3 — Web UX and verification

The current composer follows the user's simplification request: choose **Texts, Music, Images, Videos, or Research** from one dropdown, write a **Prompt**, and use one **Create** action. There is no Review button, quote-confirmation modal, starter-card grid or recent-job list on Create. History remains in Projects and Jobs. The compact desktop controls are Task, Model and Difficulty; the narrow layout retains their reading/focus order without horizontal scrolling.

**Auto** is the default model choice. The server supplies the automatic choice for the task and **Simple / Standard / Advanced** difficulty. Users can choose an explicit model, which stays selected when difficulty changes. Auto uses eligible first-party routes; it never silently sends data to a provider. Advanced research/video can use the larger configured preset. The present text/music fixtures have only one compatible model, so difficulty does not invent another model or imply measured quality. Model selection, maximum credits and fixture labeling are visible inline. Optional parameters, save-to-project, routing limitations and cancellation/partial terms are under Options and details. Explicit external choices expose destination/retention and require consent bound to the server's policy version.

The one-action path requests a server quote internally, checks it against the displayed model, release, maximum credits, price version and terms, then submits the same quote atomically. Quotes never reserve credits. An unexpected price/route/term change stops before submission, displays updated inline details and uses the normal Create action for deliberate acceptance. An explicit capability/model substitution is rejected. Expired quotes and insufficient credits leave the draft editable. The implementation retains the immutable quote and idempotency key across a lost job acknowledgement and reload; Retry creation recovers the original attempt rather than minting another quote. Editing is paused while an already-dispatched request is unresolved. REST requests have bounded timeouts. Workspace/session changes suppress stale private responses.

The app implements UX-01–UX-10 against generated DTOs with Create/Projects/Jobs/Account navigation, authorized deep links, SSE cursor recovery plus polling, canonical result/settlement, and signed media downloads. Browser drafts and pending submissions are keyed by user and workspace. Logout/401 masks private views; reauthentication can recover the scoped draft and pending request. Job execution continues server-side. Evidence dialogs display exact passages, source dates and digests, and closing returns focus to the source button. Source content is inert React text and URLs allow only HTTP(S) without embedded credentials.

Web authentication uses API-owned HttpOnly cookies and X-CSRF-Token on writes. The Vite proxy forwards /v1 to loopback8000; no native bearer token is stored in web storage. Protected requests use no-store. Signed PUT uploads omit cookies. Checkout redirects never grant credits. CPU model/media fixtures remain labeled; this UX change enables no real model/provider/store release.

Run from apps/web with the repository Node binary on PATH:

```sh
npm ci
npm run build
npm test
npm run test:e2e
npm run dev
```

Build, state/composer tests and browser checks cover automatic task/difficulty choices, exact model override, inline price bounds, direct quote/admission/stream/settlement, same-key recovery, stale quotes, low balance, scoped drafts, session expiry, evidence focus, keyboard and mobile WCAG AA automation. Independent Q9 public-API/browser cases live under tests/verification/q9 with evidence under artifacts/verification/q9. The repository's original brief remains preserved; ADR0003 and the shared UX document record the user's later override of its separate review step.

Automated Chromium/axe checks do not replace manual assistive-technology review, Firefox/WebKit/mobile Safari, live storefront testing, real-model quality, timeline/editing or native-device qualification. See implementation-status.md for those separate open items. The pinned React/Vite/TypeScript/Playwright stack and generated SDKs remain unchanged.

Images is a first-class task (`mode_group=image`) with server-selected Auto routing or an explicit compatible model. Declared width, height, fixed step bounds and seed controls use catalog validation; no client invents another image model or price. The current image routes declare text-only inputs, so reference conditioning controls are hidden and existing attachments must be removed before image creation. Each client renders an actual signed image rendition and downloads the original PNG, including dimensions and provenance. FLUX.2-klein-4B and the separately blocked Z-Image-Turbo candidate retain the server's readiness flags; UI checks alone never qualify either model. The provisional staging image credit SKU is server-owned and does not establish production pricing.

Uploads use catalog-advertised limits and MIME types, currently20MiB with no PDF decoder. Native100MB copy has been removed. Resumable multipart and the remaining project/team/account flows continue in `implementation-queue.md`.
