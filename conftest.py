"""Keep default pytest cleanup away from the running app's private model cells."""
import os
import pytest


@pytest.fixture(autouse=True)
def private_registry_test_custody(monkeypatch, tmp_path):
    # An explicitly configured qualification root remains opt-in. Ordinary
    # tests may call cleanup with development feature flags disabled, so their
    # registry must never resolve to the live .data/private-registry by default.
    if not os.getenv('TULSHE_PRIVATE_REGISTRY_ROOT'):
        monkeypatch.setenv('TULSHE_PRIVATE_REGISTRY_ROOT', str(tmp_path/'private-registry'))
