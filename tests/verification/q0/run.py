"""Record an independent suite run without claiming unexecuted dependencies passed."""

import datetime as dt
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from importlib.metadata import version

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/verification/q0"
OUT.mkdir(parents=True, exist_ok=True)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


command = [sys.executable, "-m", "pytest", "tests/verification/q0", "-q", f"--junitxml={OUT / 'junit.xml'}"]
candidate_sha = git("rev-parse", "HEAD")
source_status = git("status", "--porcelain", "--", ".", ":!artifacts/verification")
result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(OUT / "pytest.txt").write_text(result.stdout)
report = {
    "packet": "Q0", "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    "candidate_sha": candidate_sha, "dirty_source": bool(source_status),
    "runtime": platform.python_version(), "command": command,
    "exit_code": result.returncode, "api_url": os.environ.get("TULSHE_API_URL"),
    "temporal_address": os.environ.get("TULSHE_TEMPORAL_ADDRESS"),
    "s3_api_url": os.environ.get("TULSHE_S3_API_URL"),
    "dependencies": {name: version(name) for name in ("pytest", "fastapi", "psycopg", "httpx", "temporalio", "jsonschema")},
    "profile": "CPU-dev deterministic with PostgreSQL-backed API when configured",
    "real_gpu": "NOT RUN", "native_device": "NOT RUN", "provider_sandbox": "NOT RUN", "production": "NOT QUALIFIED",
}
(OUT / "run.json").write_text(json.dumps(report, indent=2) + "\n")
print(result.stdout)
print(json.dumps(report, indent=2))
sys.exit(result.returncode)
