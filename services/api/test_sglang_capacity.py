"""Real schema-isolated PG scheduling; synthetic envelopes never execute models."""
from datetime import timedelta
import os
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

from . import capacity, config, db, worker
from services.workers.gpu_policy import physical_device
from services.workers.sglang_text import ROUTE, CAPABILITY_ID, LIMITS


@pytest.fixture
def sg_capacity(tmp_path,monkeypatch,request):
    assert config.ROOT==Path(__file__).resolve().parents[2]
    original=os.getenv('TULSHE_VERIFY_DATABASE_URL',config.DATABASE_URL)
    schema='qa_sglang_capacity_'+uuid4().hex
    with psycopg.connect(original,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    def cleanup():
        with psycopg.connect(original,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    request.addfinalizer(cleanup)
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(original,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(config,'PROFILE','cpu-dev')
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED','0')
    db.migrate()
    with db.transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name) VALUES('sg_capacity_user','sg-capacity@example.test','Synthetic SG capacity')")
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('sg_capacity_workspace','Synthetic SG capacity','team')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('sg_capacity_project','sg_capacity_workspace','Synthetic SG capacity')")
    return schema


def envelope(route=ROUTE):
    value={'mode':'text','route':route,'capability_id':CAPABILITY_ID,
           'environment_profile':'gpu-staging','limits':dict(LIMITS),'parameters':{'max_output_tokens':512}}
    if route=='wikipedia-qwen38-research':
        value.update(mode='research_brief',capability_id='synthetic-model-research',
                     limits={'max_model_input_tokens':16000,'max_model_output_tokens':1024})
    elif route=='native-diffusers-image':
        value.update(mode='image',capability_id='synthetic-image',limits={},parameters={})
    elif route=='native-qwen3-tts':
        value.update(mode='speech',capability_id='synthetic-speech',limits={},parameters={})
    elif route=='fixture-vllm':value.update(environment_profile='cpu-dev',capability_id='text-standard')
    return value


def queued(route=ROUTE):
    q=envelope(route);ident=db.uid('sg_capacity_job');quote=db.uid('sg_capacity_quote')
    with db.transaction() as conn:
        resource,policy=capacity.check(conn,q)
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'sg_capacity_workspace','sg_capacity_user','sg_capacity_project',%s,%s)",
                     (quote,db.jsonb(q),db.now()+timedelta(minutes=5)))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES(%s,'sg_capacity_workspace','sg_capacity_user','sg_capacity_project',%s,%s,'synthetic',%s,'queued','reserved',0)",
                     (ident,quote,ident,db.jsonb(q)))
        conn.execute('INSERT INTO outbox(job_id,task_queue) VALUES(%s,%s)',(ident,resource['task_queue']))
        capacity.reserve(conn,ident,{'id':'sg_capacity_workspace','plan':'team'},resource,policy)
    return ident


def release(ident):
    with db.transaction() as conn:
        conn.execute("UPDATE jobs SET state='cancelled' WHERE id=%s",(ident,))
        conn.execute('UPDATE outbox SET done=true,lease_until=NULL,lease_token=NULL WHERE job_id=%s',(ident,))
        capacity.release(conn,ident)


def test_new_text_reserves_research_lane_with_text_budget_and_default_device_zero():
    q=envelope();resource=capacity.requirements(q)
    assert resource['pool_id']=='gpu-research' and resource['task_queue']=='research'
    assert resource['estimated_gpu_millis']==resource['work_units']==180000
    assert resource['context_tokens']==8512
    q['parameters']={}
    assert capacity.requirements(q)['context_tokens']==10000
    assert capacity.requirements(envelope('wikipedia-qwen38-research'))['estimated_gpu_millis']==600000
    assert physical_device(q,profile='two-a100')==0
    assert physical_device(q,profile='legacy-four-a100')==2


@pytest.mark.parametrize('other_route,queue',[
    ('wikipedia-qwen38-research','research'),('native-vllm-text','interactive'),
    ('native-diffusers-image','image'),
])
def test_sglang_serializes_with_every_existing_device_zero_lane(sg_capacity,other_route,queue):
    first=queued();other=queued(other_route)
    running=worker.claim('research',first)
    assert running is not None and running['id']==first
    assert worker.claim(queue,other) is None
    release(first)
    assert worker.claim(queue,other)['id']==other


def test_sglang_does_not_block_other_gpu_or_cpu(sg_capacity):
    sg=queued();media=queued('native-qwen3-tts');cpu=queued('fixture-vllm')
    assert worker.claim('research',sg)['id']==sg
    assert worker.claim('short-media',media)['id']==media
    assert worker.claim('interactive',cpu)['id']==cpu


def test_expired_sglang_lease_is_reclaimed_with_new_fence_without_model_dispatch(sg_capacity):
    ident=queued();old=worker.claim('research',ident)
    assert worker.claim('research',ident) is None
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(ident,))
    current=worker.claim('research',ident)
    assert current['_lease_token']!=old['_lease_token']
    with db.transaction() as conn:
        assert not worker._owns(conn,old) and worker._owns(conn,current)
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0


@pytest.mark.parametrize('kind',['maintenance','fault'])
def test_sglang_obeys_shared_device_fences_before_admission_and_claim(sg_capacity,kind):
    ident=queued();cpu=queued('fixture-vllm');media=queued('native-qwen3-tts')
    marker=(capacity.maintenance_path(0) if kind=='maintenance'
            else config.DATA_ROOT/'two-a100'/'devices'/'0'/'synthetic.poison')
    marker.parent.mkdir(parents=True,exist_ok=True);marker.write_text('synthetic-control')
    with pytest.raises(HTTPException) as denied:
        with db.transaction() as conn:capacity.check(conn,envelope())
    assert denied.value.status_code==503 and denied.value.detail['code']=='capacity_unavailable'
    assert worker.claim('research',ident) is None
    assert worker.claim('interactive',cpu)['id']==cpu
    assert worker.claim('short-media',media)['id']==media
    assert marker.exists()
