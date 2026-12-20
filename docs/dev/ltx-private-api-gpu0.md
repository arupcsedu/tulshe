# Explicit private LTX API placement on GPU0

A server-approved private production pair may use an exact five-field runtime:
`runtime_image_digest`, `executor_digest`, `source_digest`, `physical_device`,
`gpu_uuid`. Legacy three-field runtimes continue on GPU4. Public video remains
on GPU4. The trusted child context, native action, capacity pool, worker lease,
publication metadata and canonical child receipt all bind the selected device.
GPU0 uses the existing `gpu-image` lane with its full accepted 10,800-second
reservation and one running-device limit. The queue's small metadata projection
retains only the private device context required for placement, without prompts.

Migration 055 raises that lane's admitted time ceiling to cover one full
accepted native request; it does not change measured billing, inference time,
release qualification or the paused research capability. A physical maintenance
or recovery fence continues to reject admission.

Validation used an explicitly owned disposable loopback PostgreSQL instance.
The 99 existing curriculum/production/job tests passed before the focused
placement changes; two additional GPU0 tests then passed after correcting full
reservation and retained placement metadata. Seven pure runtime validation
tests and thirteen private-placement tests passed. These CPU fixtures make no
claim of native generation or model quality. Actual GPU0 native verification
requires the separately frozen private-serving image and approved pair.

The private production authority may additionally freeze `agent_capability_id`
`text-qwen35-9b`, separately from the native runtime. Each parent stores that
choice immutably; canonical quote, child binding and cancellation/publication
checks reject another model or fixture route. Existing production parents and
pilot experiments retain their original 64K route. This field does not unpause
research. A private serving coordinator must explicitly acquire and release its
owned text planning lane around native work, using the separate lifecycle hook.
Eight pure route/device controls and an additional disposable-PostgreSQL
admission control passed for this binding.

The nine-agent-call private evaluator now acquires its own 9B planning cycle
before planning, releases that exact owned profile after the execution decision,
and reacquires a separate cycle for verifier calls after native media completes.
Both normal and failure exits release only the owned planning lane after its
canonical agent jobs become terminal. An unresolved lane remains status-only;
this does not resume research or evict unrelated profiles. Cleanup of recorded
GPU0 production actions binds their approved selected device; pilot cleanup
retains its original GPU4 restriction. The focused orchestration/route suite
passed 41 CPU controls, including lane ordering and early master rejection.
