# C3 — Web UX and verification

The React/TypeScript app implements UX-01–UX-10 against centrally generated DTOs. The desktop layout uses a workspace rail, addressable Create/Projects/Jobs/Account sections, job/project IDs and source locations, a responsive composer and inline result/evidence panels. Narrow screens retain the same actions in a compact navigation rail. The visual system, mode-specific starter prompts and output provenance are intentional product UI, not sample marketing content.

The current flow is connect a seeded local account → select workspace/project/capability → enter a prompt or signed upload → review a server quote → idempotent submit → SSE with canonical polling fallback → result, citations, signed preview/download and separate reserved/spent/released lines. Reload recovers the same server history. SessionStorage drafts include both user and workspace IDs; logout masks drafts. Job execution remains server-side.

Quote edits invalidate review. The confirmation panel shows canonical cancellation and partial terms, maximum debit, funding source, price version and expiry. Missing credits and expiry retain the editable draft. Server catalog availability controls selectable models; unsupported provider/conditioning/timeline features remain hidden. Citation dialogs show retained source passages, retrieval/publication times and digests. Web source URLs accept only HTTP(S) without embedded credentials. React renders source text as inert content. Dialog close restores focus.

Web auth uses API-owned HttpOnly cookies and `X-CSRF-Token` on writes. The Vite development proxy forwards `/v1` to loopback port 8000. Native tokens are not stored in web storage. Protected requests use `cache: no-store`. Checkout redirects never grant credits; local account UI explicitly identifies storefront qualification as pending.

Run from `apps/web` with the repository Node tool on PATH:

```bash
npm ci
npm run build
npm test
npx playwright install chromium
npm run test:e2e
npm run dev
```

React 19.3.1, Vite 8.3.8, TypeScript 7.0.2, Vitest 5.1.0 and Playwright 1.65.1 are pinned in `package-lock.json`. The build typechecks generated public interfaces. Unit tests cover quote expiry, event replay/deduplication, final-state protection, unsafe citation URL rejection and Unicode SSE. Browser tests exercise real local quote/admission/result/settlement, draft recovery/signout and keyboard/mobile automated accessibility. Screenshots are in `apps/web/evidence/`.

Automated accessibility does not establish VoiceOver/TalkBack usability, mobile Safari parity or a full manual WCAG audit. Firefox/WebKit, multi-tab contention, live Stripe, real model quality and unsupported timeline/advanced media modes remain separate gates. Payment and native-device evidence are never inferred from Chromium fixtures. UX-01/02/03 map to draft and signout tests; UX-04/05 to quote and server catalog tests; UX-06/09 to job/settlement integration; UX-07/08 to signed media and citation reading; UX-10 to viewer and tenant API verification.

Sources checked for implementation: [React](https://react.dev/), [Vite requirements](https://vite.dev/guide/), [Playwright](https://playwright.dev/docs/test-intro). App source uses no external font, image or analytics request.

Independent verification found and reproduced a session-expiry masking defect. The client now clears displayed prompt, attachment, quote, evidence and catalog state on 401 while retaining only the workspace-scoped draft for reauthentication. A focused browser regression passes. Signed upload PUTs omit cookies because the signed URL carries upload authorization. External fixture routes expose provider/destination/retention and require opt-in tied to the server policy version before quoting.
