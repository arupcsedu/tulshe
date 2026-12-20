# Local signed-host engineering registration

`services.api.model_lab_engineering.register_host_result_from_files` accepts the
original completed signed-host execution return and its exact operator-owned
profile. It is a local staff/operator bridge, with no HTTP path input. It never
converts these proofs into the earlier native-probe intent/receipt format.

Call it inside the normal application database transaction, from the approved
deployment environment, with `workspace_id`, `operator_id`, external raw SHA256
pins `expected_result_sha256` and `expected_profile_sha256`, and the observed
`expected_head_epoch` and `expected_campaign_config_sha256`. Pass the actual
`result_path` and `profile_path`; no edited verification summary is accepted.
The existing host verifier checks the original signature, configuration, child,
adapter bytes, input isolation, physical device and drained custody. Its current
profile loader requires access to its signing key; this tool does not emit key
material. Historical verification uses the existing fixed read-only façade.

The registrar rechecks the current staff/workspace role and campaign head,
the canonical dataset receipt and hash-pinned retained import manifest (metadata
only), and all explicit file pins before inserting a distinct immutable
`resource_profile` slot `host-engineering:<physical device>:<native action id>`.
An exact replay returns the existing result. Reusing its action or receipt in a
different slot conflicts. Existing native probes, interruption proofs and resume
records remain unchanged. No scientific evidence kind is registered and the
two-kind metadata authority is not expanded. A new scientific source version
includes this local registrar; private API, media/agent clock, host, ML, image
and historical archive closures remain unchanged.

Only authenticated finite updates, gradient norms, adapter delta and peak
allocated memory are accepted. Dashboard pipeline time covers host entry through
post-cleanup, before final telemetry signing/persistence. Device reservation time
is the controller/admission interval and includes CPU and idle work; it is not
kernel busy time, hardware-exclusive utilization, actual USD cost or a quality
score. The exact record count, configuration and update envelope bound this
result: a four-record/two-update engineering check does not calibrate a complete
training configuration. Old probes keep pipeline and reservation unavailable.

Registration never admits a scientific matrix, approves a budget, starts training,
retries an action, opens media, grants model quality or grants release rights.
Actual deployment registration remains a separate operator action after any
current native work has fully drained.

CPU controls use labelled synthetic signed host/child proofs and inert SQL
doubles. The web regression uses intercepted HTTP and makes no model submission.
