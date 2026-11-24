# Dedicated workspace text caches

## Current two-A100 provisioning

The normal profile provisions dedicated text caches on **physical A100 0**.
`--gpu 0` is explicit below and is also the default. GPU1/2/4 are rejected for
current cache provisioning. The launcher uses the installed two-A100 controller
lock and its PostgreSQL admission/claim maintenance fence. It checks existing
cache registrations/leases, exact canonical identities, foreign allocations,
fault markers, CUDA drain and free memory before creating a cache. It stops only
attested canonical GPU0 peers; the current GPU4 profile is preserved. A foreign
allocation, including `ragbench_engine`, is retained and blocks this operation.

Only one dedicated cache can occupy GPU0 at a time. A running cache prevents
ordinary cold-profile activation on that device until it is explicitly cleaned
up. Registered caches are workspace-explicit and remain outside Auto. The shared
text/research runtimes keep prefix reuse disabled.

These commands are for an available A100 0 after the stopped two-A100 layout has
been applied. No GPU model startup or new cache registration was performed while
implementing this source packet; live reuse/output qualification is still needed.
On a fresh host, prepare the reusable private network before the GPU transition.
The following idempotent step creates only CPU/network infrastructure, rejects
an existing network with external egress, and never stops a model:

```sh
.venv/bin/python - <<'PY'
from infra.gpu.two_a100 import Docker
docker = Docker()
try:
    network = docker.call('GET', '/networks/tulshe-cache-private', missing=True)
    if network is None:
        docker.call('POST', '/networks/create', body={'Name': 'tulshe-cache-private', 'Internal': True})
        network = docker.network('tulshe-cache-private')
    assert network['Internal'] is True, 'Cache network must have no external egress'
finally:
    docker.client.close()
PY
```

Use new cell IDs and new output paths for each campaign:

```sh
.venv/bin/python -m infra.gpu.qualify_cache \
  --engine vllm --gpu 0 --cell-id cache-proof-a-20261123 \
  --workspace workspace_cache_probe_alpha --port 18320 --run
.venv/bin/python -m infra.gpu.cache_proof \
  --launch-record .data/text-cache-candidates/cache-proof-a-20261123/launch.json \
  --output .data/cache-alpha-proof-20261123.json --retire --run
.venv/bin/python -m infra.gpu.qualify_cache \
  --cleanup-launch-record .data/text-cache-candidates/cache-proof-a-20261123/launch.json --run

.venv/bin/python -m infra.gpu.qualify_cache \
  --engine vllm --gpu 0 --cell-id cache-alpha-20261123 \
  --workspace workspace_alpha --port 18321 --run
.venv/bin/python -m infra.gpu.cache_proof \
  --launch-record .data/text-cache-candidates/cache-alpha-20261123/launch.json \
  --output .data/cache-beta-proof-20261123.json --run
```

SGLang uses the same bounded launcher with `--engine sglang`, a GPU0 engine and a
CPU-only exact-tokenizer companion. Its independent proof must use the same
engine for both cells. The generated records bind the GPU0 lifetime policy and
current host-mounted wrapper hash. Create and start are separate; lost create
acknowledgements are recovered only by an exact private launch-owner label.
Failed startups remove only their attested cells. Unconfirmed cleanup/drain
persists a device fault marker and never automatically clears it.

Combine the two measurements only after independently confirming the first
container is absent. This read-only Docker lookup treats an unavailable daemon
as an error, rather than evidence of absence:

```sh
.venv/bin/python - <<'PY'
import json
from pathlib import Path
from infra.gpu.cache_proof import combine
from infra.gpu.two_a100 import Docker
first = json.loads(Path('.data/cache-alpha-proof-20261123.json').read_text())
second = json.loads(Path('.data/cache-beta-proof-20261123.json').read_text())
launch = json.loads(Path('.data/text-cache-candidates/cache-proof-a-20261123/launch.json').read_text())
docker = Docker()
try:
    absent = docker.inspect(launch['container_id']) is None
finally:
    docker.client.close()
result = combine(first, second, absent)
assert all(result['checks'].values()), 'The complete cache qualification did not pass'
with Path('.data/cache-qualified-20261123.json').open('x') as output:
    json.dump(result, output, indent=2)
PY
.venv/bin/python -m infra.gpu.register_cache \
  --launch-record .data/text-cache-candidates/cache-alpha-20261123/launch.json \
  --proof .data/cache-qualified-20261123.json --workspace-id workspace_alpha \
  --ttl-seconds 900 --run
```

Registration serializes with cold switching and cleanup, attests the exact
running GPU0 engine and CPU companion, and requires a fresh aggregate proof
bound to the current physical wrapper. Historical GPU1 proofs cannot register a
current cell. The existing signed control-runtime digest is unchanged. This
qualifies only the recorded engine/cache boundaries, not response quality or SLOs.

After current jobs and direct cache leases have drained, retire and remove the
exact registered cell:

```sh
.venv/bin/python -m infra.gpu.qualify_cache \
  --cleanup-launch-record .data/text-cache-candidates/cache-alpha-20261123/launch.json --run
```

Cleanup fences new GPU0 admissions, retires the exact registered namespace before
reset/destruction, verifies Docker absence and CUDA drain, and retains the
durable purge record for the normal cache-maintenance consumer to acknowledge.
An existing device fault does not prevent this attested scoped destruction;
every fault marker is retained and continues to block subsequent provisioning
or generation. Foreign allocations, active jobs/leases or unsafe control paths
still block cleanup before retirement/destruction.
It never claims a native reset succeeded when only destruction was verified.
Replaying cleanup preserves a subsequently activated canonical runtime. Activate
the desired normal profile explicitly with `python -m infra.gpu.two_a100 activate
text`; a stopped cache is never implicitly resumed or rebound.

The shared internal `tulshe-cache-private` network is reusable infrastructure and
is retained after cell cleanup. Candidate logs, launch journals and credentials
remain in private `.data`; they are not public proof payloads.

## Historical GPU1 proof and cache protocol

The following text records the earlier GPU1 implementation and observations.
Its old launcher/lock geometry is preserved for historical interpretation; use
the current two-A100 procedure above for new provisioning.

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
