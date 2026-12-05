# Build and run an isolated CPU development copy

Use a normal Git clone. Source, Python requirements, npm lockfile, database
migrations and the helper scripts are in the repository. The ignored `.data`,
`.venv`, `.tools`, `node_modules` and `dist` directories are recreated locally;
copying another installation's runtime files or credentials is unnecessary.

The automated workflow currently targets **Linux x86_64**, with **Python3.12**,
its `venv` module, a local Docker Engine accessible through the **default local
Docker context**, Bash, curl, tar, xz, SHA256 utilities and ripgrep installed.
Python3.12.12 is the pinned application container version. Bootstrap installs
the committed Python requirements and npm lockfile, and installs Node22.23.5
and Compose5.7.1 locally when needed. No global Python/npm packages are installed.
The Docker daemon and OS prerequisites must already be installed. Bootstrap,
image building and dependency downloads need Internet access and several GB of
free disk space. Each stack has its own Docker bridge and loopback-only published ports.
Native and external-provider routes remain disabled by default.

From the clone root:

```bash
python3.12 tools/cpu_dev.py bootstrap
.venv/bin/python tools/cpu_dev.py init --name local
.venv/bin/python tools/cpu_dev.py build --name local
.venv/bin/python tools/cpu_dev.py decoder-build --name local
```

In a second terminal, keep the authenticated host decoder broker running:

```bash
.venv/bin/python tools/cpu_dev.py broker --name local
```

Then start/check the app from the first terminal:

```bash
.venv/bin/python tools/cpu_dev.py up --name local
.venv/bin/python tools/cpu_dev.py health --name local
```

Open **http://localhost:5188**. Select Alice on the development sign-in page.
When the copy runs on a remote server, forward its web port with
`ssh -N -L 5188:127.0.0.1:5188 your-user@your-server`, then open the same
localhost URL on your machine. Only the web port needs forwarding because it
proxies the API.

The seeded creator workspace has local test credits; no payment is involved.
Create a project, select Texts and a CPU fixture model, submit a short prompt,
and open its completed result. Then select the CPU speech fixture, generate a
short clip and download its WAV. Its output passes through the real pinned
decoder sandbox via the authenticated broker. This checks browser/API/queue/
database/object/media plumbing. CPU fixture outputs remain synthetic and
labeled accordingly; no native model or voice-quality claim is made.
`up` starts PostgreSQL, API, one worker covering every CPU queue, and the web
server. Initial migrations and repeatable development seeding run at API
startup. The web server proxies `/v1` and `/webhooks` without changing cookies,
CSRF headers, signed queries or streaming responses; use the localhost URL
consistently for development authentication.

Convenience targets are `make cpu-bootstrap`, `make cpu-init`, `make cpu-build`,
`make cpu-decoder-build`, `make cpu-broker`, `make cpu-up`, `make cpu-health` and `make cpu-down`. Set `CPU_NAME=example` to
select a different initialized stack. For alternate ports, initialize directly:

```bash
.venv/bin/python tools/cpu_dev.py init --name example --web-port 5189 --api-port 8019 --postgres-port 55449
```

Each instance has a random Compose project name, fresh database/artifact
volumes, a generated database password and independently generated local
encryption/session/broker keys. Its private configuration lives in
`.data/cpu-dev/<name>`. Ports bind only to127.0.0.1; defaults are5188/8018/55448.
The existing main development ports5173/8000/55432 are refused. Project owner
labels and the sealed generated Compose configuration are checked before
Docker actions. Ambient runtime, Vite, Compose and Docker connection variables
are excluded. The helper never reads `.data/runtime-env.json` or uses the old
shared `make db` database. It does not allocate GPUs or mount model weights.

The foreground broker runs on the host because it creates the tightly limited
decoder containers. The app receives only a read-only per-project Unix socket
directory and its own0600 token copy. The raw Docker socket is never mounted
into API/worker containers. The host socket directory is0711 behind the
instance's0700 parent so image UID10001 can connect through its bind mount;
bearer authentication remains mandatory. The host token stays0600. Long clone
paths use a directory FD for Unix socket bind/readiness to avoid108-byte path
limits. Existing production broker/client recipes and sandbox limits are used
unchanged. A request never falls back to an unsandboxed codec.

`decoder-build` obtains the pinned static FFmpeg and Pillow wheel and uses the
committed font; no OS font copy is required. It uses the public decoder build
and validates its source/tool/image pins. Runtime readiness executes the real
CPU-only network-disabled isolation test before app startup. Host decoder
build-context public files receive explicit readable modes even with umask077.
Use a new instance for this broker-capable configuration; old sealed instances
are retained and can be stopped without rewriting their configuration/data.

Stop only this instance:

```bash
.venv/bin/python tools/cpu_dev.py down --name local
```

Then press Ctrl-C in the broker terminal. The foreground server removes only
its exact owned socket after its tasks drain; an unconfirmed/changed socket is
retained for inspection. `down` does not kill an unknown host process.

`down` preserves both volumes and keys; running `up` again reuses the same
instance. Existing instance names are never reset by `init`. Keep its private
configuration and volumes together if you need the local data. There is no
automatic volume deletion/reset command. Do not commit its private files.
After changing application source or web assets, run `build` before `up`.
The web build is mounted read-only from the clone, so keep that clone directory
available while the stack runs. Build output is checked before starting.

`health` verifies authenticated decoder isolation, the API/database, static web server and a public API request
through the same-origin proxy. It does not claim every product feature or a
running worker's inference quality. The manual prompt above additionally
checks the worker. If startup fails, inspect only the named project's logs
with Docker Compose; do not use a global prune or remove another stack's
volumes. Generated `compose.json` contains a local database password: do not
publish it or paste `docker compose config` output.

## What this copy does and does not require

CPU development needs no model download, GPU, cloud account or external secret.
It uses local AES object encryption with generated keys; the PostgreSQL volume
is ordinary development storage. This does not establish encrypted database
deployment, managed KMS, real identity-provider or payment acceptance.

Native model execution is separate: it requires compatible NVIDIA hardware and
drivers/container runtime, pinned large model snapshots with their licenses and
source manifests, GPU-specific runtime installation, and approved configuration.
The installed server's A100 qualifications cannot be transferred to a new
machine by copying a status document. Follow the model-specific GPU runbooks
and reverify that machine before enabling native profiles.

Authentic OIDC/passkey issuer flows, payments/providers, approved live-web
sources, managed KMS, moderation and cloud deployment need their documented
accounts, credentials and policy approvals. LTX licensed access and independent
human quality/accessibility reviews remain separate dependencies. All external
provider, native preparation and key-cutover operations remain disabled in
this CPU stack. Existing private datasets, local adapters, downloaded weights
and historical qualification evidence are not bundled into a clean clone.

On macOS, Windows, Linux ARM or other platforms, install the pinned toolchain
for that platform and adapt/requalify the workflow; the automated bootstrap
refuses to download incompatible Linuxamd64 binaries. No cross-platform claim
is made by the Linux CPU smoke test.
