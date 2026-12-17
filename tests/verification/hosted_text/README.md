# Hosted text verification

The backend tests use synthetic HTTP transports and an explicitly owned
disposable PostgreSQL instance. They do not establish live provider access.
Native GPU models do not need loading or changing for hosted text requests.

After deploying the default-disabled configuration, this opt-in check opens
the actual web app and proves all three setup entries preserve the draft and
model, display billing/key guidance, and stay absent from media/research modes:

```bash
.tools/node-v22.23.5-linux-x64/bin/node tests/verification/hosted_text/ui_smoke.mjs \
  --run-read-only-ui-check --output /absolute/new/private/hosted-ui-check
```

The application must already run on loopback ports 5173 and 8000 with its
existing Alice fixture account. The check permits one fixture login and reads;
all other mutations and remote HTTP hosts are blocked. It does not press Send,
create chats, quote, generate, prepare a model, buy credits or contact a hosted
model. Use a fresh output directory. Only a sanitized summary is written;
browser authentication and Playwright error call logs are never exported.

This check expects **unconfigured providers**. Once real provider profiles are
enabled, verify their exact configured models through a separately bounded
single-prompt campaign with real account credentials and authoritative token
usage. Do not treat mocked tests or visible model entries as live verification.

See [setup and billing](../../../docs/dev/runbooks/hosted-text-models.md).
