# Q16: official sandbox payment adapters and canonical ledger

This lane uses injected HTTP responses and ephemeral test cryptographic keys. It makes no live Stripe, App Store, Google Play, checkout or purchase call. Stripe signed notifications, Google RS256 push identity and workload OAuth assertions are verified against synthetic keys. Apple adapter tests explicitly mock the official SDK verifier boundary; they do not qualify Apple's trust chain or a real StoreKit transaction.

Protocol fixtures were checked against primary references:

- [Stripe Checkout retrieval](https://docs.stripe.com/api/checkout/sessions/retrieve) and [Charge fields](https://docs.stripe.com/api/charges/object).
- [Google ProductPurchaseV2](https://developers.google.com/android-publisher/api-ref/rest/v3/purchases.productsv2) and [SubscriptionPurchaseV2](https://developers.google.com/android-publisher/api-ref/rest/v3/purchases.subscriptionsv2).
- [Apple transaction price](https://developer.apple.com/documentation/appstoreservernotifications/price?changes=_7) and [prorated revocation percentage](https://developer.apple.com/documentation/appstoreserverapi/revocationpercentage?changes=l___2).

The PostgreSQL cases independently reconcile repeated canonical state/refund/reversal cycles, ownership bindings, encrypted references, unknown fiat accounting and subscription expiry. Exact live storefront credentials, registered products, signing/trust configuration and independent device/store sandbox runs remain qualification prerequisites.
