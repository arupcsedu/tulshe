"""CPU-only explicit GPU4 preparation using synthetic training/runtime records.

No fixture is an actual approval or native qualification. Temporary registry
writes exercise the unchanged production approval/factor validation primitive.
"""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from infra.gpu import private_ltx_approval as cli
from infra.gpu.test_private_ltx_approval import prepared
from services.model_lab.test_production import native,write

UUID='GPU-12345678-1234-1234-1234-123456789abc'


def select_gpu4(p):
    p.args.explicit_runtime_device=4;p.args.agent_scope='private-serving-v1'
    p.runtime['launch']['physical_uuid']=UUID
    p.runtime['readiness'].update(physical_device=4,physical_uuid=UUID)


def test_gpu4_is_opt_in_and_preserves_exact_device_uuid_and_original_training_lineage(prepared):
    p=prepared;select_gpu4(p)
    original_training=cli.native.private_read(p.native['training']/'result.json')
    original_intent=cli.native.private_read(p.native['intent'])
    original_receipt=cli.native.private_read(p.native['receipt'])
    value=cli.prepare(p.args,reader=p.reader)
    document=cli.native.load(value['authority_file']);pair=cli.native.load(value['pair_file'])
    assert set(document['runtime'])=={'runtime_image_digest','executor_digest','source_digest','physical_device','gpu_uuid'}
    assert document['runtime']['physical_device']==4 and document['runtime']['gpu_uuid']==UUID
    assert document['agent_capability_id']=='text-qwen35-9b'
    assert document['approved_pairs'][0]['agent_scope']=='private-serving-v1'
    assert pair['physical_device']==4 and pair['gpu_uuid']==UUID
    assert value['runtime']==document['runtime']
    assert cli.native.private_read(p.native['training']/'result.json')==original_training
    assert cli.native.private_read(p.native['intent'])==original_intent
    assert cli.native.private_read(p.native['receipt'])==original_receipt
    assert value['jobs_admitted']==value['gpu_calls']==value['model_starts']==0
    assert value['registration_performed']is False
    assert all(sql.lstrip().startswith('SELECT')for sql,_ in p.db.calls)


def test_default_gpu4_approval_remains_the_original_legacy_three_field_contract(prepared):
    value=cli.prepare(prepared.args,reader=prepared.reader)
    document=cli.native.load(value['authority_file']);pair=cli.native.load(value['pair_file'])
    assert set(document['runtime'])=={'runtime_image_digest','executor_digest','source_digest'}
    assert 'physical_device'not in pair and 'gpu_uuid'not in pair
    assert 'agent_capability_id'not in document


@pytest.mark.parametrize('damage',['wrong_device','boolean_device','missing_uuid','wrong_uuid','malformed_uuid','launch_device','missing_ready_device'])
def test_explicit_gpu4_identity_requires_matching_staged_readiness_and_uuid_before_training_or_writes(prepared,monkeypatch,damage):
    p=prepared;select_gpu4(p)
    if damage=='wrong_device':p.runtime['readiness']['physical_device']=0
    elif damage=='boolean_device':p.runtime['readiness']['physical_device']=True
    elif damage=='missing_uuid':p.runtime['launch'].pop('physical_uuid')
    elif damage=='wrong_uuid':p.runtime['readiness']['physical_uuid']='GPU-ffffffff-ffff-ffff-ffff-ffffffffffff'
    elif damage=='malformed_uuid':p.runtime['launch']['physical_uuid']=p.runtime['readiness']['physical_uuid']='device4'
    elif damage=='launch_device':p.runtime['launch']['physical_device']=0
    else:p.runtime['readiness'].pop('physical_device')
    monkeypatch.setattr(cli,'training',lambda *_:pytest.fail('bad explicit runtime reached adapter input'))
    with pytest.raises(ValueError,match='APPROVAL_EXPLICIT_RUNTIME_IDENTITY'):cli.prepare(p.args,reader=p.reader)
    assert not p.args.area.exists() and p.db.calls==[]


@pytest.mark.parametrize('scope',[None,'campaign-v1','private-preview-v1'])
def test_explicit_gpu4_preview_requires_original_private_serving_source_scope(prepared,monkeypatch,scope):
    p=prepared;select_gpu4(p);p.args.agent_scope=scope
    monkeypatch.setattr(cli,'runtime_metadata',lambda *_:pytest.fail('unapproved scope reached runtime inputs'))
    with pytest.raises(ValueError):cli.prepare(p.args,reader=p.reader)
    assert not p.args.area.exists()


def test_explicit_gpu4_cannot_select_a_different_unqualified_planner_route(prepared):
    p=prepared;select_gpu4(p);p.args.agent_capability_id='text-qwen38-27b-64k-bf16'
    with pytest.raises(ValueError,match='APPROVAL_EXPLICIT_PREVIEW_AGENT_CAPABILITY'):
        cli.prepare(p.args,reader=p.reader)
    assert not(p.args.area/'authority.json').exists()


@pytest.mark.parametrize('value',[True,'4',2,-1])
def test_explicit_device_argument_is_never_coerced(prepared,monkeypatch,value):
    p=prepared;p.args.explicit_runtime_device=value
    monkeypatch.setattr(cli,'runtime_metadata',lambda *_:pytest.fail('invalid explicit device reached inputs'))
    with pytest.raises(ValueError,match='APPROVAL_EXPLICIT_RUNTIME_DEVICE'):cli.prepare(p.args,reader=p.reader)
    assert not p.args.area.exists()


def test_new_cli_option_is_explicit_and_the_default_is_not_changed():
    option=next(action for action in cli.parser()._actions if action.dest=='explicit_runtime_device')
    assert option.default is None and option.choices==[0,4]
