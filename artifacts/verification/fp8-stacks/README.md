# One bounded FP8 stack diagnostic

The [actual receipt](actual-20261120/result.json) records one separately approved
native `/generate` request on the exact staged Qwen3.8-27B-FP8 snapshot and
immutable SGLang image. It received HTTP200 headers but no terminal text or usage
within 120.102 seconds. The 26 input tokens and 32 output-token ceiling are bounded
diagnostic inputs, not a completed inference or a latency/quality qualification.
There was no automatic retry or public FP8 activation.

The GPU2 maintenance window lasted 300.379 seconds, including 95.750 seconds to
restore the original BF16 container. Its original container/image/fingerprint,
runtime configuration SHA and previous model-control row were retained. The
candidate and private network were removed. All 16 isolation checks passed;
the extra diagnostic source directory was read-only and candidate-specific.

The candidate-only `sitecustomize.py` registered Python faulthandler handlers
in the parent and spawned/forked Python processes. At 30 and 90 seconds, the
controller checked the exact candidate identity, then checked registered
container PID/start-ticks pairs and used pidfds to signal those processes inside
that container namespace. No canonical or other host process was signaled.
The [three executed source snapshots](actual-20261120/executed-controller.py)
have hashes matching the receipt; the prior two failed diagnostic directories
remain unchanged.

Four processes were registered at each capture. Three trace files contain
Python stacks: the HTTP server, resource tracker and detokenizer. PID68's trace
remained empty despite both signal deliveries. Its scheduler role is inferred
from the single-worker launch ordering and the three identified supporting
processes; this run obtained no live scheduler Python frame. The retained
read-only process observation showed a sleeping poll state and no pending or
blocked signal; those facts do not identify the stall or prove which handler
owned SIGUSR1 after engine initialization. Raw traces and sanitized startup logs
stay private under ignored `.data/fp8-stacks/`; the receipt publishes only file
hashes, sizes and basename/function/line frames. No locals, command arguments or
environment values are captured. Python stacks do not measure CUDA kernels or
per-request GPU-seconds.

The subsequent [CPU source analysis](admission-analysis.json) inspected exact
installed allocation and admission code without another inference. Disabled
radix caching selects a one-slot ratio and disables the extra/ping-pong buffers.
Static slot allocation leaves one usable slot when configured size is one;
dummy slot zero is separate. The declared 26+32+1 token bound is below 8192.
These predicates do not establish a mandatory second state/scratch slot or an
inherently inadmissible request. Live scheduler state was not captured, so
admission, first-forward/JIT and quantized-kernel alternatives remain unresolved.
Increasing the slot count is not presented as a proven fix.

The final [CPU guard target](checks.json) has 10 passing cases, including an actual
CPU parent/fork stack capture through the signal helper, stale-PID rejection,
foreign/canonical identity refusal, one-request behavior and restoration despite
a cleanup error. These are controller checks; they do not convert the actual
failed FP8 request into an inference pass.
