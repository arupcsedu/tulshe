"""Independent CPU-only checks for GPU/tokenizer checkpoint custody.

Imported fixtures replace Docker, snapshot reads and process calls with inert
objects and synthetic temporary trees. No real runtime/resource is contacted.
"""
from copy import deepcopy

import pytest

from infra.gpu import research64k as install
from infra.gpu.test_advanced_media import files_under, world
from infra.gpu.test_research64k import long_world


@pytest.mark.parametrize("plan_only", [True, False])
def test_companion_cannot_substitute_a_new_cache_root(long_world, plan_only):
    installer = long_world.long()
    installer.stage()
    before_files = files_under(long_world.root)
    before_rows = deepcopy(long_world.docker.rows)
    before_operations = deepcopy(long_world.docker.operations)
    substituted = install.Installer(long_world.docker, long_world.cache / "different-unreviewed-root")

    with pytest.raises(RuntimeError, match="TOKENIZER_CHECKPOINT_SUBSTITUTION_REFUSED"):
        install.stage_tokenizer(substituted, plan_only=plan_only)

    assert files_under(long_world.root) == before_files
    assert long_world.docker.rows == before_rows
    assert long_world.docker.operations == before_operations


@pytest.mark.parametrize("plan_only", [True, False])
def test_companion_reverifies_the_installed_gpu_checkpoint_before_planning_or_create(long_world, monkeypatch, plan_only):
    installer = long_world.long()
    installer.stage()
    before_files = files_under(long_world.root)
    before_rows = deepcopy(long_world.docker.rows)
    before_operations = deepcopy(long_world.docker.operations)
    observed = []

    def revoked_snapshot(path, spec):
        observed.append((path, spec))
        raise RuntimeError("Independent revoked snapshot")

    monkeypatch.setattr(install.shared, "verify_snapshot", revoked_snapshot)
    with pytest.raises(RuntimeError, match="Independent revoked snapshot"):
        install.stage_tokenizer(installer, plan_only=plan_only)

    assert observed == [(installer.checkpoint, installer.spec)]
    assert files_under(long_world.root) == before_files
    assert long_world.docker.rows == before_rows
    assert long_world.docker.operations == before_operations
