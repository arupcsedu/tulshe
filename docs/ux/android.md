# C2 — Android UX and qualification

The Kotlin/Jetpack Compose app implements UX-01–UX-10 with a handset navigation bar and large-screen navigation rail. Create uses a server capability menu, editable workspace draft, system document picker, project selection and one Create action with internal quote/admission. Projects, Jobs and Account share server history and wallet state. The job sheet exposes text, media controls, citation evidence, cancellation intent and distinct reserved/spent/released values. Private files share through a scoped FileProvider; notification intents contain opaque job IDs and are authorized after login.

The generated Kotlin serialization DTOs retain canonical snake_case and Long credits. Keystore AES-GCM protects session, draft and pending-submission records. Draft keys contain user/workspace IDs. Membership/session failures mask content. On rotation the ViewModel retains intent; after process death an already-attempted submission reuses its persisted quote/key. Foreground recovery reloads server state. SSE resumes from the composite job cursor, duplicates are ignored and polling recovers gaps.

WorkManager performs bounded, checksum-bound upload, persists document access and staged upload metadata, resumes with network constraints, completes quarantine validation and never sends an unready asset in a quote. Media3 renders previews; refreshing obtains a new signed link. Browser PKCE uses Custom Tabs, exact callback/state checks and Keystore verifier/nonce storage. Live identity requires the backend exchange profile. Play Billing supports pending results, restore/requery and server verification; checkout products remain disabled until a signed test track and current storefront policy are qualified. FCM is present with auto-init disabled and no Google services configuration.

Pinned tools: Gradle 8.13 (wrapper with distribution SHA256), AGP 8.9.2, Kotlin/Compose compiler 2.1.20, SDK 35, minimum SDK 26, Java 17 bytecode and checksum-verified Temurin 17.0.21+9 build JDK. The local SDK is an ignored build dependency; standard Android Studio/CI installations may be used instead.

```bash
cd apps/android
export ANDROID_HOME="$PWD/.tools/android-sdk" # or the runner's SDK
export JAVA_HOME="$PWD/.tools/jdk-17.0.21+9" # or another compatible JDK
./gradlew --no-daemon :app:assembleDebug :app:testDebugUnitTest :app:lintDebug
./gradlew :app:connectedDebugAndroidTest
```

The emulator uses `http://10.0.2.2:8000` for the same CPU staging API. Only the debug manifest permits cleartext. Release API defaults to an unusable HTTPS host and requires an explicit qualified deployment configuration. Do not publish the DEBUG fixture account flow. Generated SDK sources are included directly from `sdk/kotlin`.

Unit tests cover expiry boundary/fail-closed parsing, scoped draft keys, unsafe deep-link rejection and 64-bit credit decoding with compatible additions. An instrumented Compose test covers sign-in/draft recreation against the local API. Hardware/emulator, TalkBack, font scaling, offline/metered recovery, process death during upload/purchase, picker denial, media export, Play Sandbox and FCM require independent native evidence. Build completion alone grants no device/store qualification. CLIENT-01–06, STORE-01 and CONTRACT-01 remain the release scenario references.

Primary references checked: [AGP 8.9](https://developer.android.com/build/releases/agp-8-9-0-release-notes), [Billing integration](https://developer.android.com/google/play/billing/integrate), [Pending purchases](https://developer.android.com/reference/com/android/billingclient/api/PendingPurchasesParams.Builder), [WorkManager](https://developer.android.com/topic/libraries/architecture/workmanager), [OAuth native applications](https://www.rfc-editor.org/rfc/rfc8252).

Actual local evidence: Android debug APK compilation, 4 JVM tests and lintDebug passed (Gradle exit 0), recorded in `apps/android/evidence/build.json` and `junit.xml`. A real API35 Google APIs x86_64 emulator booted using KVM in an isolated Docker runner; ADB repeatedly reported the device offline, so connected instrumentation did not run and is BLOCKED on stable emulator transport. The attempted runner is `apps/android/tools/run-emulator.sh`; no device/store pass is inferred from boot. External provider choices now require explicit model selection and inline provider/destination/retention consent tied to the server policy version; Auto never selects them. Device/store qualification remains separate.

Create uses a Texts/Music/Videos/Research dropdown, a visible Simple/Standard/Advanced difficulty selector and a model menu defaulting to Auto. Standard is the default difficulty. The server catalog owns the resolved route, maximum credits and honest limitations; an explicit model is never replaced on difficulty change or catalog refresh. No Review button or quote-confirmation dialog remains. One Create action obtains the internal quote and admits only unchanged visible terms. Changed/expired terms stop and update inline; uncertain admissions retain their exact quote and idempotency key across retries and process restoration. Editing stays disabled while recovery is pending. Workspace drafts retain task, difficulty, model and prompt.

The JVM suite adds server-preview, unavailable-route, explicit-pinning, external-consent, funds/retry and price/model/release/policy drift cases. The instrumented Compose journey checks Auto defaults, absence of Review and draft recreation; it remains blocked on stable emulator ADB transport. No new emulator or GPU campaign is required for this UI revision.
