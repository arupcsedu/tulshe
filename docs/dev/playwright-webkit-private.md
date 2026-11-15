# Private WebKit dependencies on Ubuntu24.04

Headless Playwright WebKit2388 (browser27.2) now launches on the local Ubuntu24.04.5 amd64 host. A real request to `http://127.0.0.1:5173/` loaded the application and found its Connect workspace button; the browser closed normally. This is launch/app-page evidence only. Q9 browser acceptance belongs to the independent verifier, and a Linux WebKit run does not qualify Safari/iOS device behavior.

The missing roots were `libgstreamer-plugins-bad1.0-0`, `libavif16` and `gstreamer1.0-libav`. APT simulation resolved67 missing packages relative to this host's already installed libraries. `apt-get download` fetched56,468,400bytes from the configured official Ubuntu noble/noble-updates repositories. `dpkg-deb --extract` expanded them under `.tools/playwright-deps/root`; no package was installed and no maintainer scripts, sudo, system configuration changes or cached-browser edits were used. Exact package versions, architectures and SHA-256 values are recorded in `infra/evidence/playwright-webkit-private.json`.

The cached `minibrowser-wpe/MiniBrowser` wrapper overwrites `LD_LIBRARY_PATH`. The private `.tools/playwright-deps/webkit-launch` instead preserves the test's private library directories and invokes the existing browser executable:

```sh
#!/usr/bin/env bash
set -euo pipefail
bundle="${TULSHE_WEBKIT_BUNDLE:-/home/arup/.cache/ms-playwright/webkit-2388/minibrowser-wpe}"
export WEBKIT_EXEC_PATH="$bundle/bin"
export WEBKIT_INJECTED_BUNDLE_PATH="$bundle/lib"
export WEBKIT_INSPECTOR_RESOURCES_PATH="$bundle/share"
export LD_LIBRARY_PATH="$bundle/lib:$bundle/sys/lib:${LD_LIBRARY_PATH:-}"
exec "$bundle/bin/MiniBrowser" "$@"
```

The private environment includes the extracted `usr/lib/x86_64-linux-gnu`, `blas`, `lapack`, `usr/lib` and `lib/x86_64-linux-gnu` directories. `GST_PLUGIN_PATH` and `GST_PLUGIN_PATH_1_0` select the extracted GStreamer plugin directory; `GST_REGISTRY_1_0` writes only the private plugin registry. `LIBGL_ALWAYS_SOFTWARE=1` requests software graphics. These variables are passed only to the test subprocess, never exported into application services or a shell profile.

Run the verifier's existing parameterized Q9 script from the project root:

```sh
.venv/bin/python - <<'PY'
import json,os,subprocess
from pathlib import Path
root=Path.cwd()
environment=json.loads((root/'.tools/playwright-deps/env.json').read_text())
subprocess.run([str(root/'.tools/node-v22.23.5-linux-x64/bin/node'),
                'tests/verification/q9/browser.mjs'],
               env={**os.environ,**environment},check=True)
PY
```

`env.json` sets `TULSHE_BROWSER=webkit` and `TULSHE_PLAYWRIGHT_EXECUTABLE_PATH` to the private launcher. Q9 writes its own results under `artifacts/verification/q9/webkit`. The smoke's exact environment and the Q9 environment are separately retained in the aggregate evidence file. No inference request was dispatched by the launch smoke.

To recreate the private dependency extraction, read the recorded package/version pairs, run `apt-get download package=version` in `.tools/playwright-deps/packages`, verify each downloaded `.deb` against its recorded SHA-256, then run `dpkg-deb --extract package.deb .tools/playwright-deps/root`. Recreate the launcher above with mode0700 and use the recorded `qa_environment` as the subprocess environment. Existing host libraries remain part of the tested baseline; this package list is the missing dependency closure for this Ubuntu host, not a complete standalone operating-system image.

The same private codec closure is also required for Firefox MP4/AAC playback on
this host. Independent web verification reused an existing conditioned MP4:
host-only Firefox stayed at `readyState=0`; with the documented private
`LD_LIBRARY_PATH` (and without a WebKit executable override), playback reached
`ended` in 7.8 seconds. No new model generation was needed for this codec check.
