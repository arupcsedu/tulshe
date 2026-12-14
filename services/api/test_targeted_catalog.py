"""Injected catalog construction and quote resolution; no live probes or SQL."""
from copy import deepcopy
from importlib import import_module

import pytest
from fastapi import HTTPException
from services.api import catalog,config,jobs,operations,rights,routing,fixed_json,fixed_tools

PUBLIC=[('text-qwen35-9b','services.workers.text_registry','native-vllm-text'),
        ('text-qwen38-27b','services.workers.sglang_text','native-sglang-text'),
        ('text-qwen38-27b-64k-bf16','services.workers.sglang64k_text','native-sglang-text-64k-bf16')]
FAMILIES=[('services.workers.text_registry','dedicated_capabilities'),('services.research.registry','capabilities'),
 ('services.research.web','capabilities'),('services.research.web_reasoning','capabilities'),
 ('services.research.frozen_reasoning','capabilities'),('services.research.registry','model_capabilities'),
 ('services.workers.media.native.registry','capabilities'),('services.workers.media.native.music120','capabilities'),
 ('services.workers.media.native.video720','capabilities'),('services.workers.media.native.video_hd','capabilities'),
 ('services.workers.media.native.conditioned_registry','capabilities'),('services.workers.media.native.story_video_spec','capabilities'),('ml.pretrained_registry','capabilities'),
 ('ml.private_registry','capabilities'),('services.api.native_private','capabilities'),
 ('services.workers.image.registry','capabilities'),('services.api.provider_runtime','capabilities')]


def cap(ident,route,available=True):
    return {'id':ident,'model_id':'original-public-model','mode':'text','route':route,'release_id':'original-v1',
      'available':available,'readiness':'dev_ready'if available else'blocked','unavailable_code':None if available else'route_unavailable',
      'environment_profile':'gpu-staging','inputs':['text'],'outputs':['text'],'limits':{'max_input_tokens':8000,'max_output_tokens':2000},
      'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':2000}},
      'checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64,'retention_days':30}


@pytest.fixture
def constructors(monkeypatch):
    calls=[]
    for ident,module,route in PUBLIC:
        def build(days,ident=ident,route=route):
            calls.append(('public',ident,days));return {**cap(ident,route),'retention_days':days}
        monkeypatch.setattr(import_module(module),'capability',build)
    for module,function in FAMILIES:
        def build(*args,module=module,function=function,**kwargs):
            calls.append((module,function,args,kwargs));return []
        monkeypatch.setattr(import_module(module),function,build)
    monkeypatch.setattr(catalog,'workspace_document_capabilities',lambda *a:[])
    monkeypatch.setattr(fixed_json,'decorate',lambda row:{**deepcopy(row),'json_decorated':True})
    monkeypatch.setattr(fixed_tools,'decorate',lambda row:{**deepcopy(row),'tools_decorated':True})
    return calls


@pytest.mark.parametrize('ident,module,route',PUBLIC)
def test_exact_public_text_only_constructs_its_selected_family_and_same_capability(constructors,ident,module,route):
    complete=catalog.capabilities('pro',workspace_id='workspace-a')
    expected=next(c for c in complete['capabilities']if c['id']==ident)
    constructors.clear()
    targeted=catalog.capabilities('pro',workspace_id='workspace-a',capability_id=ident)
    assert targeted['capabilities']==[expected]
    assert constructors==[('public',ident,config.PLANS['pro']['retention_days'])]
    assert expected['json_decorated']and expected['tools_decorated']
    assert expected['cancel_terms']==routing.CANCEL_TERMS
    assert 'ten minutes'in expected['partial_terms']if '64k'in ident else expected['partial_terms']==routing.NATIVE_TEXT_PARTIAL_TERMS
    body={'capability_id':ident,'mode_group':'text','selection':'explicit'}
    assert routing.resolve(complete['capabilities'],body)==routing.resolve(targeted['capabilities'],body)


@pytest.mark.parametrize('ident',['auto','not-registered','private-opaque-release','text-workspace-dedicated'])
def test_unknown_auto_and_dynamic_ids_keep_full_catalog_scope(constructors,ident):
    catalog.capabilities('pro',workspace_id='workspace-b',capability_id=ident)
    assert len([c for c in constructors if c[0]=='public'])==3
    assert any(c[0]=='ml.private_registry'and c[2][1]=='workspace-b'for c in constructors)
    assert any(c[0]=='services.api.native_private'and c[2][1]=='workspace-b'for c in constructors)
    assert any(c[0]=='services.workers.text_registry'and c[1]=='dedicated_capabilities'and c[2][1]=='workspace-b'for c in constructors)


def test_selected_availability_is_refreshed_on_every_request_not_cached_by_new_path(monkeypatch,constructors):
    module=import_module(PUBLIC[0][1]);state={'available':True};calls=[]
    def build(days):calls.append(days);return cap(PUBLIC[0][0],PUBLIC[0][2],state['available'])
    monkeypatch.setattr(module,'capability',build)
    first=catalog.capabilities('pro',capability_id=PUBLIC[0][0])
    state['available']=False
    second=catalog.capabilities('pro',capability_id=PUBLIC[0][0])
    assert first['capabilities'][0]['available']is True and second['capabilities'][0]['available']is False and len(calls)==2
    with pytest.raises(HTTPException)as error:routing.resolve(second['capabilities'],{'capability_id':PUBLIC[0][0]})
    assert error.value.status_code==503 and error.value.detail['code']=='route_unavailable'


@pytest.mark.parametrize('selection,ident,expected',[('explicit','text-qwen35-9b',{'capability_id':'text-qwen35-9b'}),
 (None,'text-qwen38-27b',{'capability_id':'text-qwen38-27b'}),('auto','auto',{}),
 ('explicit','private-opaque-release',{'capability_id':'private-opaque-release'})])
def test_quote_and_revalidated_admission_preserve_exact_explicit_catalog_scope(monkeypatch,selection,ident,expected):
    seen=[];filtered=[]
    value=cap('text-qwen35-9b','native-vllm-text')
    if ident!='auto':value['id']=ident
    def feed(plan,workspace_id=None,**kwargs):seen.append((plan,workspace_id,kwargs));return {'capabilities':[value]}
    monkeypatch.setattr(jobs,'capabilities',feed);monkeypatch.setattr(jobs,'project',lambda *a:None)
    monkeypatch.setattr(operations,'filter_capabilities',lambda conn,payload:(filtered.append(payload)or payload))
    class Resolved(Exception):pass
    monkeypatch.setattr(jobs,'assert_text_quote',lambda *a:(_ for _ in()).throw(Resolved()))
    body={'capability_id':ident,'project_id':'project-a','input':{'prompt':'Original task.'},'parameters':{}}
    if selection is not None:body['selection']=selection
    with pytest.raises(Resolved):jobs.validate_quote(None,{'id':'workspace-a','plan':'pro'},body)
    assert seen==[('pro','workspace-a',expected)]and len(filtered)==1


@pytest.mark.parametrize('blocked',['maintenance','paused','withdrawn'])
def test_targeted_capability_still_passes_identical_operational_and_rights_filters(monkeypatch,constructors,blocked):
    monkeypatch.setattr(operations,'control',lambda conn,cap:{'paused':True}if blocked=='paused'else None)
    monkeypatch.setattr(rights,'withdrawn',lambda conn,cap:blocked=='withdrawn')
    from services.api import capacity
    monkeypatch.setattr(capacity,'device_unavailable',lambda device:blocked=='maintenance')
    targeted=catalog.capabilities('pro',capability_id=PUBLIC[0][0])
    filtered=operations.filter_capabilities(None,targeted)
    with pytest.raises(HTTPException)as error:routing.resolve(filtered['capabilities'],{'capability_id':PUBLIC[0][0]})
    assert error.value.status_code in{403,503}
    assert error.value.detail['code']in{'route_unavailable','route_suspended','release_retired'}


@pytest.mark.parametrize('ident,module,route', PUBLIC[2:])
def test_prepared_sglang_revision_matches_catalog_and_mismatches_still_block(monkeypatch, constructors, ident, module, route):
    from services.api import model_preparation as preparation
    raw = {**cap(ident, route), 'upstream_revision': 'c'*40}
    monkeypatch.setattr(import_module(module), 'capability', lambda days: deepcopy(raw))
    monkeypatch.setattr(preparation, 'enabled', lambda: True)
    monkeypatch.setattr(preparation, 'resolve', lambda *args: ({'pins': {'upstream_revision': 'c'*40}}, 'd'*64))
    monkeypatch.setattr(preparation, 'live', lambda profile: True)
    for kwargs in ({}, {'capability_id': ident}):
        selected = next(item for item in catalog.capabilities('pro', **kwargs)['capabilities'] if item['id'] == ident)
        assert selected['upstream_revision'] == selected['checkpoint_revision'] == 'c'*40
        preparation.assert_live_for_quote(None, {'plan': 'pro'}, selected)
        changed = {**selected, 'checkpoint_revision': 'e'*40}
        with pytest.raises(HTTPException) as error:
            preparation.assert_live_for_quote(None, {'plan': 'pro'}, changed)
        assert error.value.status_code == 503 and error.value.detail['code'] == 'release_retired'
    assert 'checkpoint_revision' not in raw


def test_existing_explicit_checkpoint_revision_is_preserved(monkeypatch, constructors):
    ident, module, route = PUBLIC[0]
    raw = {**cap(ident, route), 'upstream_revision': 'engine-revision', 'checkpoint_revision': 'model-revision'}
    monkeypatch.setattr(import_module(module), 'capability', lambda days: deepcopy(raw))
    selected = catalog.capabilities('pro', capability_id=ident)['capabilities'][0]
    assert selected['upstream_revision'] == 'engine-revision' and selected['checkpoint_revision'] == 'model-revision'
