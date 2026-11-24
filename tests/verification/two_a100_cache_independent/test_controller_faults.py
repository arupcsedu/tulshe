"""Ordinary cold activation shares the independently audited fault boundary."""
from pathlib import Path

import pytest

from infra.gpu import two_a100
from test_custody import world,mutated


@pytest.mark.parametrize('kind',['poison','unreadable','symlink','not-directory','overflow'])
def test_fault_control_directory_rejects_uncertain_or_fenced_states(tmp_path,kind):
    base=tmp_path/'faults'
    if kind=='not-directory':base.write_text('Not a directory')
    elif kind=='symlink':base.symlink_to(tmp_path/'absent',target_is_directory=True)
    else:
        base.mkdir()
        if kind=='poison':(base/'controller.poison').write_text('Retain this fault')
        if kind=='unreadable':base.chmod(0)
        if kind=='overflow':
            for index in range(257):(base/str(index)).touch()
    try:
        with pytest.raises(RuntimeError):two_a100.assert_fault_controls_clear(base)
    finally:
        if kind=='unreadable':base.chmod(0o700)
    if kind=='poison':assert (base/'controller.poison').read_text()=='Retain this fault'


def test_absent_and_readable_empty_fault_controls_are_clear(tmp_path):
    assert two_a100.assert_fault_controls_clear(tmp_path/'missing') is None
    base=tmp_path/'empty';base.mkdir()
    assert two_a100.assert_fault_controls_clear(base) is None


@pytest.mark.parametrize('legacy',['media-gpu4','gpu1-shared','resident-hardening/devices'])
def test_unreadable_legacy_faults_block_ordinary_activation_before_db_or_peer_mutation(world,monkeypatch,legacy):
    base=world.root/'.data'/legacy;base.mkdir(parents=True);(base/'retained.poison').write_text('Never bypass or clear')
    base.chmod(0)
    monkeypatch.setattr(two_a100,'status',lambda docker:{})
    monkeypatch.setattr(two_a100,'admission_maintenance',lambda device:pytest.fail('Uncertain fault reached database admission'))
    monkeypatch.setattr(two_a100,'activate_owned',lambda *args:pytest.fail('Uncertain fault reached model mutation'))
    try:
        with pytest.raises(RuntimeError):two_a100.activate(world,'text')
    finally:base.chmod(0o700)
    assert mutated(world)==[]
    assert world.rows[world.deployment['cells']['text']['id']]['State']['Running'] is True
