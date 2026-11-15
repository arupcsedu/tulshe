# Payment channel implementation and execution gates

The original fixture checkout remains deterministic and local. Official channel
adapters are implemented separately in `services/api/payment_channels.py` and
`commerce.py`; the default app does not enable store purchases or call vendors.

Stripe uses test-only credentials, fixed API origin and version, a raw-body
timestamped HMAC signature, server-created Checkout/Portal sessions, canonical
Checkout/invoice/subscription/payment-intent/charge reads and scoped reference
aliases. Apple uses the official App Store Server Library3.1.2 with explicit Apple
root certificates, online chain/revocation verification and Sandbox environment;
transaction and renewal/status reads must match the bundle, product and opaque
appAccountToken. Google uses a mounted service account, short-lived scoped OAuth,
subscriptionsV2/productsv2 canonical reads, verified Pub/Sub push JWTs and the
registered package/SKU plus obfuscated account ID. No client success or webhook
state directly grants credits.

Canonical observations serialize under the workspace lock, with immutable audit
and journal records. Current-snapshot deduplication allows verified→grace→verified
recovery. Unique channel transactions grant once; renewals are separate canonical
transactions. Subscription expiry is reprojected before admission. Refund and
refund-reversal journals preserve original lot expiry, account for consumed credits
and restore only actually reversed available credits. Partial Stripe refunds use
integer rational rounding; Apple prorated revocation uses signed milli-percent.
Apple/Google receipt prices are excluded from authoritative fiat accounting until
financial-report ingestion is qualified. Stripe amounts represent gross recorded
payments/refunds, not processor-fee-adjusted bank settlement.

The deployment must mount an effective, expiring policy at
`TULSHE_PAYMENT_POLICY_FILE` and set `TULSHE_PAYMENT_SANDBOX_ENABLED=1` only after
independent store-sandbox qualification. Each channel requires `enabled:true`,
`sandbox_qualified:true` and registered SKUs matching the versioned product book.
All three gates default off. Production purchases have no enable path here.
`/v1/billing/config` exposes eligible products and public opaque account binding;
secrets and encrypted purchase references are never returned. Stripe secret files,
Apple private key/certificate configuration, Google workload credentials and push
audience/service identity are required. Non-development reference encryption needs
`TULSHE_PAYMENT_RECORD_KEY_FILE` containing a mounted Fernet key. Fixture fallback
keys are restricted to the explicit cpu-dev profile.

Independent offline coverage lives in `tests/verification/q16/`. Mock transports,
generated test RSA keys and mocked Apple SDK boundaries prove protocol/reducer
behavior; they are not evidence of real store receipts, storefront eligibility,
App Store/Play review, payout reconciliation or production readiness.

Sources checked during implementation:

- [Stripe webhook signatures and delivery](https://docs.stripe.com/events/manage-webhook-endpoints)
- [Apple official server library](https://github.com/apple/app-store-server-library-python)
- [Apple verifier security fix in3.1.2](https://github.com/apple/app-store-server-library-python/security/advisories/GHSA-8f6j-263m-g72x)
- [Apple recorded transaction price and financial-report guidance](https://developer.apple.com/documentation/appstoreserverapi/price)
- [Apple prorated revocation percentage](https://developer.apple.com/documentation/appstoreserverapi/revocationpercentage)
- [Google subscription lifecycle and canonical source](https://developer.android.com/google/play/billing/lifecycle/subscriptions)
- [Google subscription API](https://developers.google.com/android-publisher/api-ref/rest/v3/purchases.subscriptionsv2/get)
- [Google one-time purchaseV2 state and quantity](https://developers.google.com/android-publisher/api-ref/rest/v3/purchases.productsv2)
