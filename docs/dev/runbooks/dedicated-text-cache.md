# Dedicated workspace text caches

Shared language and research cells retain `cache_mode: disabled`. A dedicated
cell is an explicit workspace capability; Auto does not select it. The operator
must first qualify the exact immutable checkpoint/tokenizer/template/image,
control shim, input/output/context limits and concurrency. Ed25519 profiles bind
those values, workspace, origins, deployment cell, meter contract, proof digest
and an expiry of at most one hour. A new cell/profile needs a new quote.

`services.workers.text_cache.DedicatedCacheStore` stores cross-process admission
leases and epochs in a private SQLite control directory. Its authority and
inference/control credentials are private files. Profiles never rebind a cell to
a new workspace or release. Prefix reuse is only inside that one cell. Host,
storage, hierarchy and public-prefix tiers remain disabled. There is no shared
cache namespace option pretending to isolate multiple workspaces.

`invalidate(workspace_id=None, release_id=None, event_id=..., reason=...)` is a
synchronous local fence with no HTTP. At least one scope is mandatory. It retires
cells and invalidates every active lease immediately. An event records its
original affected cells, so replay cannot silently retire a newly created cell.
The PostgreSQL `cache_invalidations` outbox commits user deletion alongside the
existing asset/account deletion boundary; rollback may over-invalidate safely.
Cleanup retries native drain/reset and attested container destruction. A failed
reset remains visibly unverified even when destruction proves the cell absent.
Deletion is not reported as physically purged until destruction is verified.
Expired cells follow the same retirement path. There is no automatic reactivation.

The private engine shim denies native administrative routes, checks distinct
inference/control credentials and exact workspace/release headers, counts the
whole streaming response, drains before reset, and retires after a successful
native reset. For vLLM with every external connector/offload tier disabled, reset uses
`reset_running_requests=False, reset_connector=False`; asking to reset a
nonexistent connector returns false in this exact build. The pinned vLLM
upstream HTTP reset discards the engine result; the
shim instead checks the native boolean. SGLang checks the native flush result.
vLLM requires `--enable-prompt-tokens-details`: this exact build omits the details
object for zero reuse. That conditional-zero behavior is an explicit signed meter
contract; positive reuse must be observed during qualification. SGLang likewise omits zero details in the pinned usage processor and requires
`--enable-cache-report`; its separate conditional-zero contract is signed. Unqualified/disabled profiles still reject reported reuse.

The isolated launcher is `python -m infra.gpu.qualify_cache --engine vllm|sglang
--cell-id cache-... --workspace ... --port 18320 --run`. This local maintenance
launcher only permits assigned GPU1, existing pinned public Qwen3.5-9B bytes, an
internal Docker network, read-only model/source mounts and credential-scoped
private cells. It does not download weights or alter canonical services. Hold
`.data/text-cache-maintenance/gpu1.lock` for the entire maintenance window. The
private bridge address is signed into the profile: Docker internal networks on
this host deliberately do not publish ingress ports. Only dedicated signed
profiles permit that private 172.16/12 origin. API/workers need no Docker socket
for inference; the host cleanup controller owns destruction authority.

`python -m infra.gpu.cache_proof --launch-record ... --output NEW.json --retire
--run` reserves evidence before credentials/network access and runs two public
synthetic requests of at most eight output tokens. The aggregate proof requires
observed reuse, workspace/release denial, verified native reset, retired request
denial, destruction of the first cell and zero cached tokens in a separately
launched replacement namespace. No reset/resume or cross-tenant reuse is inferred.
No prompts, credentials or generated content are written to evidence. Startup
logs are redacted; launch records and keys remain private under `.data/`.

The local image service remains co-resident during these maintenance probes.
Their timing does not qualify isolated GPU latency, production SLOs, response
quality, long contexts, host offload or fleet throughput. The two engine probes
use the same public 9B checkpoint; the canonical research cell uses 27B BF16 and
is not a paired model-quality comparison.

Run focused source checks with `python -m unittest services.workers.test_text_cache
services.workers.test_text_adapter services.workers.test_text_client
services.workers.test_text_registry`, then
`pytest -q services/api/test_cache_lifecycle.py`. Database tests create and drop
disposable schemas; they never reset the active app database.

After the complete aggregate proof passes for the current control SHA, explicitly
register an already running immutable cell with
`python -m infra.gpu.register_cache --launch-record PRIVATE/launch.json --proof
PUBLIC/qualified.json --workspace-id EXACT_WORKSPACE --ttl-seconds 900 --run`.
The registrar verifies the running Docker identity and authenticated control
identity, signs the exact profile, and prints only its non-secret pins/expiry.
It cannot rebind the launch workspace. Missing `--run`, a changed workspace or an
invalid TTL fails before control-store/network access. Registration provisions
one explicit workspace capability; it does not enable caches on shared cells.

All API, worker and cleanup processes in this local profile must use the same
private `TULSHE_TEXT_CACHE_ROOT` control store. Cross-process fencing was tested
on this one host. Multi-host cache controllers, network-filesystem SQLite locks,
fleet reuse and regional failover are not qualified by this packet. Restoring a
registry backup never restores a warm cache; provision a fresh empty cell and
qualify its immutable profile again.

Future GPU1 cache windows now require every FLUX/audio/Wan CUDA process to be
explicitly drained and unloaded first. The launcher refuses any visible GPU1
compute PID or device poison marker. A separate `text_cache_entrypoint` rechecks
the exact GPU UUID after acquiring `/shared/gpu1.lock`, bounds CPU threads, and
holds that physical mutex for the full engine lifetime. The signed
`text_cache_runtime.py` and its control digest remain unchanged. Historical
co-resident cache evidence remains historical; this source hardening did not run
another GPU campaign. Other GPU1 model routes stay unloaded/unready during an
exclusive dedicated-cache window. There is no co-residency override.
