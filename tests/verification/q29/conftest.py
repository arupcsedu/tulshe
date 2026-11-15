"""Disposable PostgreSQL schema; no real worker consumes these queued jobs."""
from q19.conftest import isolated,verification_dsn
