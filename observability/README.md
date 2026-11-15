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

Full OTel propagation/export, Prometheus/Grafana alert routing, GPU DCGM, budget
and billing-drift alert automation, multi-zone SLO burn and on-call integration
remain deployment work. The local backup/restore and capacity tools are runnable;
they do not establish regional RPO/RTO, fleet goodput or paid-provider availability.
