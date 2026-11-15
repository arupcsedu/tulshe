"""Explicit environment profiles. CPU fixtures cannot enable live model routes."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILE = os.getenv("TULSHE_PROFILE", "cpu-dev")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe")
DATA_ROOT = Path(os.getenv("TULSHE_DATA_ROOT", str(ROOT / ".data"))).resolve()
_SIGNING_FILE=os.getenv('TULSHE_SIGNING_KEY_FILE')
SECRET = Path(_SIGNING_FILE).read_text().strip() if _SIGNING_FILE else os.getenv("TULSHE_SIGNING_KEY", "cpu-dev-signing-key-do-not-use-outside-loopback")
WEB_ORIGIN = os.getenv("TULSHE_WEB_ORIGIN", "http://localhost:5173")
PRICE_VERSION = "price_2026_11_v2"
TERMINAL = {"completed", "partial", "failed", "cancelled"}
PLANS = {
    "free": {"credits": 100, "price_minor": 0, "active_jobs": 1, "retention_days": 7},
    "creator": {"credits": 4000, "price_minor": 1999, "active_jobs": 2, "retention_days": 30},
    "pro": {"credits": 9500, "price_minor": 3999, "active_jobs": 4, "retention_days": 90},
    "team": {"credits": 22500, "price_minor": 9999, "active_jobs": 10, "retention_days": 180},
    "enterprise": {"credits": 0, "price_minor": None, "active_jobs": 10, "retention_days": 180},
}

def assert_profile():
    if PROFILE != "cpu-dev" and SECRET.startswith("cpu-dev"):
        raise RuntimeError("Non-development profiles require TULSHE_SIGNING_KEY")
    if len(SECRET)<32:raise RuntimeError('Signing credentials must contain at least32characters')
