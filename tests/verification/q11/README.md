# Q11: identity and workspace administration

Independent public HTTP checks use newly created disposable PostgreSQL identities and workspaces. They cover recent step-up versus token refresh, cross-tenant reads, one-use/email-bound/expired/revoked invites, pending-seat concurrency, role escalation and last-owner protection, post-quote spend/role/provider policy changes, malformed settings, redacted support scope/expiry, and session revocation.

```sh
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
.venv/bin/python -m pytest tests/verification/q11 -q
```

SQL only provisions independent synthetic identities or advances the expiry of records owned by the test. Fixture step-up proves server enforcement mechanics; live OIDC/MFA remains a separate qualification lane.
