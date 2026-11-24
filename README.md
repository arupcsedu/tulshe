# Tulshe

The [November 24 calculator packet](docs/dev/calculator-tools-20261124.md) adds
one bounded local tool with verified fractions and durable whole-result recovery.
Backend, actual Temporal/browser, portable and web checks pass; native activation
stays off. Only A100s 0 and 4 are configured. Remaining work is tracked in the
[execution queue](docs/dev/execution-queue.md) and 193-row audit.

A local development foundation for a shared text, sound, video and research
workspace. The repository preserves the complete [development brief](docs/tulshe-dev.md)
and [design report](docs/multimodal_ai_platform_design.pdf).

The current local app connects React/TypeScript, SwiftUI and Kotlin/Compose clients
to a FastAPI/PostgreSQL control plane with atomic credit reservations, durable jobs,
event recovery, signed assets, a purchase sandbox and bounded research. The default
profile uses clearly labeled deterministic outputs. GPU model tests, native builds,
storefronts and live providers have separate qualification records.

```sh
make bootstrap
make db
make api       # terminal 1: http://127.0.0.1:8000
make worker    # terminal 2
make web       # terminal 3: http://127.0.0.1:5173
```

Choose **Connect workspace** and the local Alice account. Select Texts, Music,
Videos or Research, enter a prompt, and click **Create**. Auto selects the model
for the task and difficulty; an explicit model is optional. Maximum credits stay
visible inline, with no separate review step. Revisit the job to inspect its
result and settlement. Bob is a
Free account and Sam has viewer access. Existing data is preserved when seeding.

See [development commands](docs/dev/README.md), [implementation status](docs/dev/implementation-status.md),
[verification](docs/dev/verification.md), [shared UX](docs/ux/shared.md) and
[model compatibility](docs/dev/model-compatibility.md). No public deployment has
been made.
