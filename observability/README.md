# Local observability and qualification

Use `/healthz` for the control-plane/database probe. Durable job events expose
actual transitions; PostgreSQL outbox leases expose queue recovery. No prompt,
receipt, bearer token, signed URL or source passage belongs in operational logs.
Default launch commands disable HTTP access logging because query strings carry
signed artifact capabilities. `redaction.operational_fields` is an allowlist for
worker diagnostics. High-cardinality request/job IDs belong only in scoped audit
records; tenant IDs are never public metric labels.

`infra/gpu/qualify_text.py` and its accompanying commands record actual hardware,
runtime/revision/image and completion measurements when an engine is enabled.
Fixture token pacing, CPU codec time and tiny CPU training loss are different
evidence from real GPU inference and must never populate an inference SLO chart.

`telemetry.py` now supplies explicit OTel SDK spans/metrics, a private Prometheus
view and bounded labels. `encrypted_export.py` stores local trace spools using the
versioned AES-GCM keyring. The outer `error_boundary.py` prevents raw database row
data from appearing in unhandled exception traces. Automatic SQL/HTTP-body capture
is deliberately absent. Stream chunks and authoritative token counts are distinct.

`config/alerts.rules.json` contains multi-window burn, financial-integrity,
settlement, queue, safety, deletion and provider rules; the pinned Promtool check
and synthetic incident tests validate them. `dashboard.json` is a private Grafana
dashboard; `collector.yaml` requires mTLS and filters trace attributes again.

Operations metrics/readiness/quarantine and moderation review/appeal live behind
private workload authentication, with staff+step-up on mutations. Detailed commands,
encrypted restore, epoch fencing, key custody and exact deployment qualifications
are in [the platform runbook](../docs/dev/runbooks/platform-operations.md).

On-call destinations, qualified safety taxonomy/model/reviewers, regional recovery,
KMS custody, complete GPU KV/DCGM integration, production workload performance and
contracted overflow remain deployment/qualification work. No local test declares
regional RPO/RTO,80/152-GPU fleet goodput or provider availability.
