# Local web identity and recovery

The development stack includes a real Keycloak authorization server over TLS and
an isolated Mailpit mailbox. They exercise browser authorization-code/PKCE,
account linking, password recovery and OTP verification without a mobile client
or an external identity/email account. These are synthetic local accounts.

```sh
docker pull quay.io/keycloak/keycloak@sha256:0f198be292568439d700cdbfb893e69a6009bb43a94a06a945b1d3d506c76b13
docker pull axllent/mailpit@sha256:aef2aacc11f075ec0fb6874275ee4a421e688e11a96ebb296134d1735c7761ce
.venv/bin/python -m infra.local_identity start
.venv/bin/python tools/dev-services.py restart api api-s3
```

The launcher creates a private test CA, TLS key, realm configuration and random
credentials under `.data/local-identity/`, all excluded from Git. The primary,
secondary linking and OTP fixtures are `credentials.json`,
`credentials-secondary.json` and `credentials-mfa.json`. Read them locally for
manual testing; do not copy passwords, OTP seeds, recovery URLs or browser traces
into evidence. Password recovery changes the provider password; the acceptance
test updates the corresponding private fixture file after success.

Keycloak uses an optimized image built from the pinned upstream digest, read-only
root, bounded CPU/RAM, persistent private local H2 data and an internal Docker
network. Its test SMTP destination is the local mailbox. Mailpit has no configured
relay. Host forwarders bind only `127.0.0.1`, attest their network/container owner,
and record PID start times. The API verifies the generated CA through
`OIDC_CA_BUNDLE_FILE`; it does not disable TLS verification.

Use **http://localhost:5173** consistently. Cookies, invitation URLs and the exact
registered callback use that host. Mixing it with `127.0.0.1` creates separate
browser cookie stores. The browser must trust the generated local test CA for
`https://localhost:18443`. Automated local identity tests use a dedicated browser
context that accepts this issuer's test certificate; that setting does not change
API verification or production TLS settings.

For a remote development machine, forward the same loopback ports:

```sh
ssh -N -L 5173:127.0.0.1:5173 -L 8000:127.0.0.1:8000 \
  -L 18443:127.0.0.1:18443 -L 18025:127.0.0.1:18025 USER@73.251.38.252
```

The mailbox is at `http://localhost:18025`. Use the app's provider sign-in and
the provider's Forgot password link for an app-bound recovery journey. The Account
recovery link also opens the configured provider account portal. No mail is sent
to a real mailbox.

The OTP account has a real TOTP credential. The issuer adds `pwd` only after the
password execution and `otp` only after a successful OTP execution, with a
five-minute reference age. The BFF requires fresh strong authentication and a
linked subject for sensitive OIDC verification. Password-only authentication
cannot satisfy that requirement. Local fixture verification remains explicitly
identified as a CPU development aid.

The container/TLS setup follows the official
[Keycloak container guide](https://www.keycloak.org/server/containers) and
[TLS configuration](https://www.keycloak.org/server/enabletls). AMR values follow
the pinned release's
[completed-authenticator mapper](https://github.com/keycloak/keycloak/blob/26.7.0/services/src/main/java/org/keycloak/protocol/oidc/mappers/AmrProtocolMapper.java),
rather than a constant claim that asserts MFA. Mailpit's version checks and remote
styling are disabled through its documented
[runtime options](https://mailpit.axllent.org/docs/configuration/runtime-options/).

Production issuer registration, independent account-recovery policy and managed
database/secret custody remain deployment qualification. This local server does
not authorize an external deployment.
