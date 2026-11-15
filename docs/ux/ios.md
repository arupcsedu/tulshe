# C1 — iOS UX and qualification

The SwiftUI source implements UX-01–UX-10 using native Create, Projects, Jobs and Account tabs. iPad uses `NavigationSplitView`. The toolbar hosts the workspace menu. Create supports the generated catalog, scoped drafts, native file import, project selection and one Create action with inline maximum credits. Job sheets show saved text, cancellation intent, separate settlement values, source passages and native AVPlayer controls. Source dialogs preserve platform focus behavior. ShareLink supports export. Account has server export/deletion and signout.

The app uses Swift structured concurrency, centrally generated Codable DTOs with Int64 credits, Keychain session/draft custody, API-scoped authorization, SSE cursors plus snapshot polling, and foreground recovery. System OIDC uses `ASWebAuthenticationSession`, PKCE S256, state, nonce and exact callback validation; the backend must verify issuer/audience/signature before issuing a Tulshe session. No configured OIDC provider exists in this CPU profile, so only DEBUG fixture login is available. Release login fails closed.

Background URLSession uploads copy selected files into app-owned storage and persist upload metadata, bound checksum/MIME/size/project, then complete validation before use. Kill/relaunch completion reconciliation is not yet device-qualified. StoreKit purchase/restore passes signed transactions to the server and finishes only after verified server status; configured products and store presentation remain disabled. APNs route handling accepts opaque job IDs, with server authorization before viewing; provider registration requires an enabled push profile.

The repository includes XcodeGen project input, application source, XCTest state/integer compatibility tests and an XCUITest one-step Create journey. On a Mac with Xcode and XcodeGen:

```bash
cd apps/ios
xcodegen generate
xcodebuild -project Tulshe.xcodeproj -scheme Tulshe -destination 'platform=iOS Simulator,name=iPhone 16' CODE_SIGNING_ALLOWED=NO test
```

Run the same command against an available iPad destination for split-layout acceptance. The app targets iOS 17+. Set `TULSHE_API_URL` in the run/test scheme to the staging API reachable from that runner. Localhost is appropriate only when the API runs on the Mac or is explicitly forwarded. Release must use an approved HTTPS API and configured identity/client IDs.

**Actual status:** source and test targets created. Syntax parsing of the previous Swift source/test set PASSED in an official Swift 6.1.2 Linux container, with exact image digest, source hashes, command and exit 0 in `apps/ios/evidence/syntax.json`. This parser-only D0 check does not resolve or typecheck Apple frameworks. Mac/iOS SDK typecheck, Xcode build and simulator execution remain BLOCKED; no macOS runner, Apple signing account, StoreKit sandbox or physical device is present. No native build/device/store/push pass is claimed. Verify Dynamic Type, VoiceOver, Reduce Motion, compact/split views, AV interruption, expired inline terms, killed background upload, authorized deep link, pending/cancelled/verified/restored purchase and export on native runners before release. These map to CLIENT-01–06 and STORE-01. Current synthetic media does not establish AI model quality or Bengali support.

Primary API references: [System web authentication](https://developer.apple.com/documentation/authenticationservices/aswebauthenticationsession), [StoreKit purchase result](https://developer.apple.com/documentation/storekit/product/purchaseresult), [StoreKit verification](https://developer.apple.com/documentation/storekit/verificationresult), [OAuth native applications](https://www.rfc-editor.org/rfc/rfc8252).

External provider models require explicit selection and inline consent showing provider, destination and retention from the server. Auto excludes external providers. The consent record binds the server policy version; unavailable terms block Create. Native device qualification remains separate.

The Create screen now has Texts/Music/Images/Videos/Research and Simple/Standard/Advanced dropdowns, with Auto and Standard selected initially. An optional model menu pins explicit choices. Server routing metadata supplies the displayed model, price cap and limitations, including a clear statement when difficulty levels share the same unqualified fixture. There is no quote-review sheet or Review button. Create obtains an internal quote and submits it only if the inline capability/model/release/route/price/policies match. Changed or expired terms update inline and require a new deliberate Create action; pending retries retain the original quote and key, including Keychain recovery. Scoped drafts persist the task, difficulty, model and prompt.

`CreateRulesTests` adds routing, explicit-pinning and term-drift regressions for the Mac test target. `Checks/AutoRoutingSmoke.swift` runs the portable Foundation routing rules against the generated DTOs and frozen fixtures on Linux; this is D0 logic evidence and does not replace an iOS SDK build. Parser, portable checks and native limitations are recorded separately.

Images is a first-class task (`mode_group=image`) with server-selected Auto routing or an explicit compatible model. Declared width, height, fixed step bounds and seed controls use catalog validation; no client invents another image model or price. The current image routes declare text-only inputs, so reference conditioning controls are hidden and existing attachments must be removed before image creation. Each client renders an actual signed image rendition and downloads the original PNG, including dimensions and provenance. FLUX.2-klein-4B and the separately blocked Z-Image-Turbo candidate retain the server's readiness flags; UI checks alone never qualify either model. The provisional staging image credit SKU is server-owned and does not establish production pricing.

Uploads use catalog-advertised limits and MIME types, currently20MiB with no PDF decoder. Native100MB copy has been removed. Resumable multipart and the remaining project/team/account flows continue in `implementation-queue.md`.
