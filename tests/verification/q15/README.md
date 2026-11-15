# Q15: native text and durable inference intent

Two bounded real GPU requests exercise the public API: an authoritative 64-token-capped completion and an early stop that preserves partial text while releasing the unmeasured hold. The checks compare persisted token events, replay cursors, model/checkpoint/runtime/tokenizer/template pins, usage, PostgreSQL intent and one ledger settlement. Auto and explicit fixture routes remain distinct.

Additional cases reject undeclared parameters, modality-only input fields and owned attachments before dispatch. Controlled failover cases use a new lease and an empty node-local journal; an existing canonical PostgreSQL intent must prevent any call to inference, preserving already saved text or releasing the failed job. These failover cases do not kill the shared engine.

Use the standard explicit API/PostgreSQL test environment, with the private text runtime enabled by the service owner. Actual outputs remain synthetic verification prompts and establish smoke behavior only, with no quality/SLO qualification.
