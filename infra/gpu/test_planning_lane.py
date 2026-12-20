"""Inert controller tests: no Docker, database, model, GPU or network calls."""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

import pytest

from infra.gpu import planning_lane as p


@pytest.fixture
def world(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);state=tmp_path/'two-a100';state.mkdir(mode=0o700)
    rows={'text-id':{'Id':'text-id','State':{'Running':False,'StartedAt':'cold'}},
          'research-id':{'Id':'research-id','State':{'Running':False,'StartedAt':'cold'}},
          'story-id':{'Id':'story-id','State':{'Running':True,'StartedAt':'unrelated'}}}
    deployment={'cells':{key:{'id':ident,'image':'sha256:'+'a'*64}for key,ident in [('text','text-id'),('research','research-id'),('story','story-id')]}}
    calls=[];world=SimpleNamespace(stop_error=False,rows=rows,calls=calls)
    def stop(ident):
        calls.append(('stop',ident));rows[ident]['State']['Running']=False
        if world.stop_error:raise TimeoutError('Synthetic lost stop acknowledgement')
    docker=SimpleNamespace(inspect=lambda ident:deepcopy(rows[ident]),stop=stop,client=SimpleNamespace(close=lambda:None))
    def activate(_docker,key,_deployment):
        calls.append(('activate',key));rows['text-id']['State']={'Running':True,'StartedAt':'owned-'+str(sum(c[0]=='activate'for c in calls))}
    @contextmanager
    def exclusive():yield
    @contextmanager
    def maintenance(device):
        assert device==0;calls.append(('maintenance',device));yield
    def drained(device):
        assert device==0
        if rows['text-id']['State']['Running']or rows['research-id']['State']['Running']:raise ValueError('Synthetic GPU0 context')
        calls.append(('drained',device))
    gpu=SimpleNamespace(STATE=state,CELLS={'text':SimpleNamespace(device=0,port=18000),
        'research':SimpleNamespace(device=0,port=18011),'story':SimpleNamespace(device=4,port=18122)},
        Docker=lambda:docker,exclusive=exclusive,admission_maintenance=maintenance,
        applied=lambda _:deepcopy(deployment),attest_clone=lambda *_:None,
        foreign_allocations=lambda *_:[],drained=drained,assert_activation_faults_clear=lambda _:None,
        activate_owned=activate,stop_proxy=lambda port:calls.append(('stop_proxy',port)),
        fence_controller=lambda device,value:calls.append(('fence',device)))
    monkeypatch.setattr(p,'_controller',lambda:gpu)
    monkeypatch.setattr(p,'_physical_guard',lambda _docker,ident:calls.append(('physical_guard',ident)))
    world.owner={'kind':'model_lab_production','id':'parent-one','config_sha256':'a'*64,'capability_id':p.CAPABILITY}
    world.jobs=lambda:[{'id':'agent-one','state':'completed','capability_id':p.CAPABILITY,'parent_id':'parent-one'}]
    return world


def test_acquisition_and_release_are_once_only_and_preserve_other_profiles(world):
    before=deepcopy(world.rows['story-id']);record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    assert world.rows['text-id']['State']['Running']is True
    assert p.acquire_owned_planning_lane(world.owner,guard=lambda:True)==record
    receipt=p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    assert receipt['physical_drain_confirmed']and receipt['research_pause_changed']is False
    assert p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)==receipt
    assert world.calls.count(('activate','text'))==world.calls.count(('stop','text-id'))==1
    assert world.rows['story-id']==before and world.rows['research-id']['State']['Running']is False


def test_next_cycle_requires_successful_previous_release(world):
    record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    next_owner={**world.owner,'cycle':'verify'}
    with pytest.raises(ValueError,match='OTHER_CYCLE_UNCONFIRMED'):
        p.acquire_owned_planning_lane(next_owner,guard=lambda:True)
    p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    assert p.acquire_owned_planning_lane(next_owner,guard=lambda:True)['owner']['cycle']=='verify'
    assert world.calls.count(('activate','text'))==2


def test_resident_gpu0_is_never_evicted_or_claimed(world):
    world.rows['research-id']['State']['Running']=True
    with pytest.raises(ValueError,match='GPU0_NOT_COLD'):
        p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    assert not any(c[0]in{'activate','stop','fence'}for c in world.calls)


@pytest.mark.parametrize('damage',['running','foreign-parent','wrong-model'])
def test_release_requires_only_terminal_bound_agent_jobs(world,damage):
    record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    row=world.jobs()[0]
    row.update({'running':{'state':'running'},'foreign-parent':{'parent_id':'another'},
                'wrong-model':{'capability_id':'text-qwen38-27b-64k-bf16'}}[damage])
    with pytest.raises(ValueError,match='AGENT_JOBS_NOT_TERMINAL'):
        p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=lambda:[row])
    assert world.rows['text-id']['State']['Running']is True
    assert not any(c[0]=='stop'for c in world.calls)


def test_changed_start_epoch_and_missing_authority_prevent_stop(world):
    record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    with pytest.raises(ValueError,match='AUTHORITY'):
        p.release_owned_planning_lane(record,guard=lambda:False,agent_jobs=world.jobs)
    world.rows['text-id']['State']['StartedAt']='a-different-activation'
    with pytest.raises(ValueError,match='START_CHANGED'):
        p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    assert not any(c[0]=='stop'for c in world.calls)


def test_lost_stop_acknowledgement_never_replays_or_restarts(world):
    record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True);world.stop_error=True
    with pytest.raises(TimeoutError):p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    with pytest.raises(ValueError,match='ORIGINAL_UNCERTAIN'):
        p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    with pytest.raises(ValueError,match='OTHER_CYCLE_UNCONFIRMED'):
        p.acquire_owned_planning_lane({**world.owner,'cycle':'verify'},guard=lambda:True)
    assert world.calls.count(('stop','text-id'))==1 and ('fence',0)in world.calls


def test_released_cycle_cannot_be_used_for_a_fresh_activation(world):
    record=p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    p.release_owned_planning_lane(record,guard=lambda:True,agent_jobs=world.jobs)
    with pytest.raises(ValueError,match='ALREADY_RELEASED'):
        p.acquire_owned_planning_lane(world.owner,guard=lambda:True)
    assert world.calls.count(('activate','text'))==1
