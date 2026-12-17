# OpenAI, Claude and Gemini in the web client

The Text model picker includes OpenAI, Claude (Anthropic) and Gemini (Google).
Until an operator configures a provider, its entry opens setup help and does
not change the draft's model or submit a request. Configured model names and
IDs come from the approved server profile, rather than a hardcoded list that
can become obsolete. These initial integrations accept text prompts and
eligible chat context; they do not add hosted image, audio or video generation.

Auto continues using local models. Hosted requests require an explicit model
choice, the displayed provider handling consent, an allowed workspace provider,
the existing paid-credit entitlement and a valid server profile. Browser code
never receives API keys or private profile paths. Test/allowance credits do not
pay a supplier's API invoice.

## Accounts and billing

A monthly consumer chat subscription is not required to obtain API access.
You need a developer account, a valid API key and sufficient API quota or
credits for the selected model. Model availability and billing are specific
to the provider account.

| Provider | Account setup | API billing |
| --- | --- | --- |
| OpenAI | [API keys](https://platform.openai.com/api-keys) | [API billing](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform) is separate from ChatGPT billing. Eligible subscriptions may offer promotional credits for a linked API organization. |
| Claude | [Claude Console](https://platform.claude.com/) | [Console usage credits or invoicing](https://support.claude.com/en/articles/8977456-how-do-i-pay-for-my-claude-api-usage). Some current plans include monthly API credits after linking a Console organization. |
| Gemini | [Google AI Studio API keys](https://aistudio.google.com/api-keys) | [Limited free access for eligible models](https://ai.google.dev/gemini-api/docs/pricing); paid models and higher limits need API billing. Free and paid tiers have different data-use terms. |

These billing references were checked on December 17, 2026. Check the provider's
current rates, account limits and terms before enabling a model. Tulshe credits
and supplier currency charges are separate records; a token count does not
prove an invoice amount.

## Provision credentials on the server

Use dedicated developer API credentials for this application. Do not copy
browser sessions, consumer chat cookies or coding-tool login tokens into a
provider profile. Keep credentials out of Git, screenshots and chat messages.

Create a directory accessible only by the application service account:

```bash
umask 077
mkdir -p /absolute/private/hosted-text
chmod 700 /absolute/private/hosted-text
```

Use your secret manager to write each provider key as an owner-only regular
file. An interactive alternative avoids putting a key in command history:

```bash
.venv/bin/python - <<'PY'
import getpass, os
from pathlib import Path
target = Path('/absolute/private/hosted-text/openai.token')
value = getpass.getpass('Developer API key: ').strip()
if not value or not value.isascii() or any(c.isspace() for c in value):
    raise SystemExit('A nonempty API key without whitespace is required')
fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write(value + '\n')
PY
```

Use separate files for Claude and Gemini. Share only the profile/key-file
locations with the operator performing activation, never their contents.

## Operator activation

The integration is disabled by default. Configure a private profile file and
set these server settings through the existing runtime configuration:

```text
TULSHE_EXTERNAL_TEXT_ENABLED=1
TULSHE_EXTERNAL_TEXT_PROFILES_FILE=/absolute/private/hosted-text/profiles.json
```

Start from the [disabled profile template](../../examples/hosted-text-profiles.template.json).
Copy it into the private directory with mode `0600`. The sample's prices and
cost limits are illustrative placeholders, not supplier rates or approved
Tulshe prices. Replace every `REPLACE_WITH_…` value, set the actual budgets and
price, and record the actual reviewed terms before enabling it. The template
cannot make a hosted call as supplied: its profile and approval flags are off.

Up to eight distinct model profiles can be configured, including multiple
models from the same provider. Every profile ID must match its nested
`model_profile.id`. Use these fixed provider/endpoint pairs:

| Provider ID | `model_profile.base_url` | Protocol |
| --- | --- | --- |
| `openai` | `https://api.openai.com/v1` | Chat Completions; choose the output-token parameter required by the approved model. |
| `anthropic` | `https://api.anthropic.com/v1` | Native Messages; set `output_token_parameter` to `max_tokens`. Set `anthropic_workspace_id` if required by the credential's scope. |
| `google` | `https://generativelanguage.googleapis.com/v1beta` | Native `generateContent`; set `output_token_parameter` to `max_tokens` for the internal profile. |

The profile binds the provider and exact model/response-model IDs, credential
file, region and retention terms, policy/rate revisions and expiry, approved
Tulshe price, supplier cost ceiling, and execution authorization. The nested
model profile bounds input characters, output tokens, call count, total output
tokens, request duration and local response retention. Do not enable a sample
profile with guessed prices, invented policy approvals or placeholder IDs.
The declared aggregate spend must cover `max_calls × cost_ceiling_minor`.
Local response retention must exceed the request timeout by at least 60
seconds. These declarations and token limits do not replace the provider
account's actual spending controls or prove an eventual supplier invoice.

Use provider IDs `openai`, `anthropic` and `google` in workspace allowlists.
Local model routing and the two-A100 inventory do not need modification.
Hosted requests consume no local GPU allocation. Apply the normal service
deployment procedure after changing server configuration, then refresh the
web catalog. A provider choice with setup required is not a completed connection
test.

The normal PostgreSQL migrations include `049_external_text_capacity.sql`,
which creates a separate bounded `external-text` resource pool. Existing media
provider and GPU pools retain their settings. The private text operation store
automatically adds compact completion receipts when opened; older rows without
an authoritative completion digest cannot authorize a new public result.

Before a real first request, confirm the API account's spending limits and
choose a short, nonprivate test prompt with a small output cap. Submit once
with a stable request identity and retain the receipt. After a timeout or
uncertain acceptance, inspect that original operation; do not send a new
request to retry it automatically. Verification requires a completed answer,
matching model identity and authoritative token usage for each provider.

The earlier [private MCP runbook](mcp-external-text.md) remains available for
operator-only OpenAI-compatible endpoints. Its prior local Qwen test does not
qualify an OpenAI, Claude or Gemini account.
