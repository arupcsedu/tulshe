"""Record Q9 public-API results against one candidate and environment."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/verification/q9"
OUT.mkdir(parents=True, exist_ok=True)
def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
sha = git("rev-parse", "HEAD")
dirty = bool(git("status", "--porcelain", "--", ".", ":!artifacts/verification"))
command = [sys.executable, "-m", "pytest", "tests/verification/q9", "-q", f"--junitxml={OUT / 'junit.xml'}"]
result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(OUT / "pytest.txt").write_text(result.stdout)
report = {"packet": "Q9", "candidate_sha": sha, "dirty_source": dirty, "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "command": command, "exit_code": result.returncode, "api_url": os.getenv("TULSHE_API_URL"), "profile": "PostgreSQL-backed CPU-dev API with deterministic routes", "live_model_quality": "NOT QUALIFIED"}
(OUT / "run.json").write_text(json.dumps(report, indent=2) + "\n")
print(result.stdout)
print(json.dumps(report, indent=2))
sys.exit(result.returncode)
