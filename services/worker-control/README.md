# Workflow runtime

Python implementation lives in `services/worker_control/` so it can be imported.
The default CPU dispatcher runs real PostgreSQL leases/outbox with deterministic
workers; it makes no Temporal qualification claim. To use Temporal:

```sh
docker compose -f infra/compose.yaml --profile durable up -d temporal
python -m services.worker_control.temporal_worker worker --queue interactive
python -m services.worker_control.temporal_worker relay
```

Run one worker process for each queue (interactive, research, media, provider,
encoding, training). Stop the CPU dispatcher before choosing Temporal; jobs with
workflow intent are excluded from CPU claims. Relay records intent before submit,
reuses the stable workflow ID across lost acknowledgement and marks dispatch
after success/already-started. Activities carry only a job ID. The database owns
job state, scoped payloads, output publication and the single terminal settlement.
