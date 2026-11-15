# Client implementation queue

Baseline: `29e76f2`. Client owner has exclusive write ownership of `apps/web/`, `apps/ios/`, `apps/android/` and `docs/ux/`. Shared schemas/SDKs and API endpoints remain coordinator-owned. The later user instructions preserve one Create action and extend creation to Images. Continue this queue after each candidate; do not stop after the image foundation.

| Packet | Exact owned paths | Dependency | State / next work |
| --- | --- | --- | --- |
| C-IMAGE | `apps/web/src/{App,composer,icons}.tsx/ts`, native Create rules/store/views, image tests, platform UX docs | Image catalog/schema and quarantined image worker | Implemented in client source: Images, Auto/manual compatible models, declared image parameters, actual PNG preview/download and reference gating. Web build/15 units/image browser, Android build/lint/13 JVM tests and portable Swift checks pass. Root owns the independent real image GPU runtime evidence. Continuing C-UPLOAD and C-PROJECTS next. |
| C-UPLOAD | `apps/web/src/uploads.ts`, native upload services/stores, upload tests | Coordinator multipart reserve/list/renew/complete/abort API | Queued: checksum-bound resumable parts, persisted upload identity, per-file retry/abort/recovery, no unready input use. |
| C-PROJECTS | `apps/web/src/project/*`, native project/history views, project tests | Existing project PATCH/history; centrally declared timeline/export API | Queued: rename/archive/version history, lineage, project assets, accessible trim/order/captions/master editor and real export job journey. |
| C-TEAM | `apps/web/src/account/*`, native workspace/account views, team tests | Membership/invite/role/spend policy endpoints | Queued: workspace creation/switch, invite and revoke, role-aware controls, canonical spend policy and privacy/account controls. |
| C-AUTH | Web session/OIDC controls and native SystemIdentity/IdentityBrowser integration | Existing `/v1/auth/oidc/start`, exchange/link; provider discovery/config | Queued: configured system-browser auth, callback recovery, explicit linking, refresh/session/account controls. External identity qualification remains separate. |
| C-BILLING | Web/native account/billing adapters and tests | Existing plans/checkout/verify/purchases; canonical channel/portal capabilities | Queued: server-driven plans, pending purchase/restore/requery/management and refund display, no client credit grants or invented live eligibility. |
| C-QUALIFY | `apps/*/evidence`, `docs/ux/{shared,web,ios,android}.md` | Integrated source candidates | After each slice: web build/unit/browser; Android build/JVM/lint; portable Swift rules and syntax. Record Mac, native-device, storefront and real-model gates separately. |

No paid calls, gated model downloads, publication or signing is performed by the client owner. Existing CPU fixtures may prove control-flow and genuine codecs; they do not prove live model quality. Root owns real image runtime integration and GPU allocation.
