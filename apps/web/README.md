# Web workspace

The composer has one Create action, five task types, automatic or explicit model selection, and task difficulty. It displays the server's maximum charge inline. Changed quote terms stop admission for another deliberate Create attempt; uncertain requests retain their original quote and idempotency key.

On the configured two-A100 server, Auto uses a compatible real native model. Create loads an approved cold model and continues only the original unchanged request; a reload restores no automatic generation permission. Explicit cold model selections retain Prepare model followed by Create. The [native Auto report](../../docs/dev/composer-auto-native-20261211.md) records actual text/song/image/video cases.

Projects contain resumable source uploads, metadata-only upload/scanning/rejection status, immutable source previews, a versioned timeline, captions, source-preserving copies and priced media or report exports. Pending sources cannot be previewed or added to a timeline. Safety case links live in upload/result status. Downloads request fresh permission, enforce the accepted size/MIME/SHA256 and stop across account/workspace changes. Signed file receipts can be verified and downloaded separately. A receipt does not assess model quality.

Account includes identity linking, recent verification, sessions, workspace invitations and policy, canonical purchases, temporary support grants, export and deletion. Account/project deletion erases the corresponding local draft and retry metadata; late callbacks cannot recreate erased content. Logout preserves workspace drafts. Reading preferences are local to the browser.

Staff is shown only for the server's current staff flag. Its BFF rechecks staff membership and recent verification on every operation. It exposes bounded local training, registered-release lifecycle, cache retirement, safety decisions, local billing simulation and isolated encrypted recovery checks. Browser state never contains a service, vendor or signing credential. Real live restoration, key retirement, load campaigns and independent human promotion attestations remain separate operator procedures.

## Run and verify

Use the project Node22 toolchain on PATH. Start the API and web through `tools/dev-services.py`, then open the canonical local origin `http://localhost:5173`.

```sh
npm --prefix apps/web run build
npm --prefix apps/web test
npm --prefix apps/web run test:e2e -- tests/browser/backend-web.spec.ts
```

`TULSHE_BROWSER=chromium|firefox|webkit` selects the Playwright engine. Firefox media and WebKit on this host use the private official codec closure described in `docs/dev/playwright-webkit-private.md`. Load its process environment for WebKit; remove its WebKit executable path and set `TULSHE_BROWSER=firefox` for Firefox. `TULSHE_WEB_OUTPUT` separates each campaign's reports. Test output uses umask077; identity traces remain private because they can contain one-time URLs.

The default browser cases use isolated synthetic PostgreSQL tenants, local purchase events, real uploads, decoding and protected downloads. Incoming vendor webhooks and APNs/FCM installation transports are service/native boundaries, not ordinary browser actions. No test silently enables a payment vendor.

Physical or credential fixture tests require explicit opt-in and resource coordination:

| Variable | Purpose |
| --- | --- |
| `TULSHE_WEB_LOCAL_IDENTITY=1` | Local TLS issuer, mail-sink password recovery and MFA fixtures; credentials stay in ignored private files. |
| `TULSHE_WEB_TRAINING=1` | Bounded CPU optimization, registration, warm-cell reuse, canary/rollback and cancellation. |
| `TULSHE_WEB_MUSIC_TRAINING=1` | One fixed CC0 two-step GPU4 mechanics action; no promotion or quality approval. |
| `TULSHE_WEB_NATIVE_PROFILES=...` | Explicit comma-separated canonical profile names from `backend-native.spec.ts`; each selected case creates one actual job. |
| `TULSHE_WEB_CONDITIONED=1` | One scheduled CC0 reference-conditioned GPU4 job. |
| `TULSHE_WEB_NATIVE_AUDIO=1` | One scheduled native audio-conditioned GPU1 job using an original PCM master excerpt. |
| `TULSHE_WEB_NATIVE_WAN=1` | One scheduled GPU1 animation of original synthetic mannequin artwork with its scoped CC0 rights record; no real-person consent qualification. |
| `TULSHE_WEB_REUSE_CONDITIONED=1` | Play an existing accepted result without generation. |
| `TULSHE_WEB_DELETE_CONDITIONED=1` | Revoke its source and verify derivative denial, after reuse checks finish. |
| `TULSHE_WEB_CACHE=1` | Exactly two prompts in a registered dedicated cell, measured reuse, then source-triggered retirement and purge. |

Physical results are bounded integration evidence. They do not establish broad human quality, fleet SLOs, native-device qualification or production approval. The backend-to-web inventory and per-campaign evidence are under `artifacts/verification/web-backend/`.

The isolated Auto UI regressions intercept every API request and start their own loopback server on5198; they perform no native or database calls:

```sh
npm --prefix apps/web run test:e2e -- --config tests/auto-selection.config.ts
```
