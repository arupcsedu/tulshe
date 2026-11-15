# Private job notifications

`services/push` implements device registration, revocation, a durable PostgreSQL outbox and official APNs/FCM transports. The default environment cannot register or send. No vendor request was sent during implementation or tests.

## Contract and privacy

Generated PushConfiguration, PushRegistrationRequest, PushRegistration, PushRevokeRequest and JobPushPayload models live in the shared SDKs. GET `/v1/push/config` exposes token-free eligibility. Authenticated POST `/v1/push/installations` binds one installation to a current account, login session and selected authorized workspaces. A random device secret proves installation custody; a separate rotating binding/revocation secret permits offline logout to queue narrowly scoped POST `/v1/push/installations/{id}/revoke` without a surviving login or CSRF token. Authenticated DELETE is also available. A monotonically increasing persisted client revision fences late registration and revocation requests. At most20 active installations are accepted per account.

Only a job's creating account receives its terminal state. Outbox payloads contain version, event ID, installation/binding IDs, workspace/job IDs and one terminal state. APNs uses fixed generic alert copy; FCM uses data-only messages and locally checks the active account, opt-in workspace, permission, binding and event deduplication before displaying generic copy. Prompts, outputs, account names, report text, signed download URLs and credentials never enter notification bodies. A tap crosses current authentication and membership checks before fetching the job. Provider acceptance does not prove device delivery.

Tokens are AES-GCM encrypted with contextual installation/platform/app AAD. Device/revocation proofs and token identity are hashed. Keys are injected through a rotatable key ring. Revocation erases encrypted token material and cancels queued deliveries. Expired registrations are disabled after30days; disabled records and outbox records are retained at most30days by the sender cleanup path. Pending notifications expire after1hour. Up to8 attempts use bounded exponential backoff/Retry-After; expired sender leases recover after90seconds. A lost provider acknowledgement can redeliver the same event ID; Android deduplicates it and uses a stable job notification ID. APNs collapse IDs merge per-job updates, subject to platform behavior. Already accepted/in-flight generic platform alerts cannot be recalled reliably; stale taps do not reopen another account's content.

## Integration

Apply `services/api/migrations/030_push.sql` using the normal migration runner. Inject the existing transaction function into `runtime.create_service`. Include `create_router(service, authenticate, transaction, fail)` in the API. The root integration is `services/api/notifications.py`; its cached factory must be cleared after environment overrides in tests.

Run `service.store.expire(conn, services.push.models.now())` from periodic API cleanup regardless of delivery/registration flags, so disabling sends does not suspend token/outbox retention. This maintenance does not contact a vendor.

Call `service.enqueue_job_state(conn, job_id, durable_terminal_event_sequence, state)` inside the **same transaction** as a terminal job transition. The store rereads authoritative job ownership/state and deduplicates `(installation,job,sequence)`. Call `service.store.revoke_session(conn, token_hash)` inside logout/session rotation and `revoke_user(conn,user_id)` during account deletion. The root has wired these hooks. Delivery claims and immediate pre-send rechecks verify current session, user, membership, project and job state. These rechecks prevent new sends after committed revocation; a provider request already in flight remains best effort.

Registration follows this lock order: per-user advisory lock, explicitly sorted workspace SHARE locks, user SHARE, session SHARE, sorted membership SHARE, installation advisory/row lock, then canonical token advisory lock. Mutations touching installations and outbox lock installations before deliveries. Account deletion must retain compatible sorted workspace→user→session→installation→membership ordering. Never replace explicit ordered registration locks with a combined join whose row-lock order depends on a query plan.

Run `python -m services.push.worker --once` to inspect the disabled sender. Network execution additionally requires the explicit `--allow-network` CLI flag, qualified configuration and delivery enablement. Run it as a dedicated process without automatic HTTP tracing: APNs necessarily embeds its device token in the request path. HTTP client logging is suppressed; never log raw provider exceptions, URLs, bodies, device state or registration requests.

## Configuration gates

All flags default off and accept only literal `1`. Registration requires `PUSH_REGISTRATION_ENABLED`, `PUSH_PROVIDER_TERMS_ACCEPTED`, a valid token vault and a configured/qualified platform. Delivery additionally requires `PUSH_DELIVERY_ENABLED`. Qualification flags are `PUSH_APNS_QUALIFIED` and `PUSH_FCM_QUALIFIED`; they must remain off until separately evidenced signed-device/provider testing and approved terms.

- `PUSH_TOKEN_KEYS_JSON`: JSON map of key ID to base64 32-byte AES key; `PUSH_TOKEN_ACTIVE_KEY_ID` selects the writing key. Keep old keys during rotation; never commit real values.
- `PUSH_APNS_CONFIG_JSON`: `key_file`, `team_id`, `key_id`, `topic`, `environment` (`sandbox` or `production`). The PEM must contain a P-256 key and HTTP/2 support must be installed.
- `PUSH_FCM_CONFIG_JSON`: `service_account_file`, `project_id`, `app_ids` (registered Android package IDs). The service account must match the project and fixed Google OAuth endpoint. The adapter requests only `firebase.messaging` scope.

Android additionally needs the registered Firebase application resources and `-PtulshePushEnabled=true`. iOS needs a signed app with the correct APS entitlement (template `apps/ios/TulshePush.entitlements.example`), matching bundle/topic and `TulshePushEnabled=true`. Both native flags are false in this repository. The settings toggle requires explicit user opt-in before asking the OS for notification permission. Revocation/logout removes local delivered notifications immediately and persists server revocation for reconnect. Foreground callbacks reconcile permission changes and scopes.

## Evidence

Owner tests under `services/push/tests` exercise mocked APNs JWT/HTTP2 and FCM OAuth/HTTPv1, retry classification, encrypted key rotation, actual isolated PostgreSQL registration/revocation/lease recovery, owner-only minimal payloads, invalid-token races and disabled no-network behavior. Use `PUSH_TEST_DATABASE_URL` for PostgreSQL tests; they create and drop a unique isolated schema. No real credentials are needed. Independent API-hook/race checks live under root verification paths.

Native evidence separates JVM/portable rules, emulator UI/process recovery and unavailable signed-device/vendor execution. APNs, live FCM receipt, real OS token rotation and sandbox store purchases remain unqualified.

Protocol references: [Apple APNs requests](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns), [Apple token authentication](https://developer.apple.com/documentation/usernotifications/establishing-a-token-based-connection-to-apns), [Firebase HTTPv1](https://firebase.google.com/docs/cloud-messaging/send/v1-api). These were checked against official documentation on2026-11-15.
