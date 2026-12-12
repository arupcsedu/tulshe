"""Owned PostgreSQL/public HTTP activity checks; synthetic rows, no generation.

Root alone executes this against a fresh owned CPU PostgreSQL service. Import
guards reject main/default connections before loading the schema fixture.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import json
import os
import re
import stat
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg.conninfo import conninfo_to_dict

if os.getenv('TULSHE_JOB_ACTIVITY_OWNED_TEST')!='1':
    pytest.skip('Explicit owned activity test opt-in required',allow_module_level=True)

_candidate=os.getenv('TULSHE_VERIFY_DATABASE_URL')or os.getenv('DATABASE_URL')
if not _candidate:raise RuntimeError('Explicit disposable PostgreSQL is required')
if any(os.getenv(k)for k in('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE','PGHOST','PGPORT','PGDATABASE','PGUSER')):
    raise RuntimeError('Alternate PostgreSQL route forbidden')
_keys={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
_info=conninfo_to_dict(_candidate)
if set(_info)-_keys or not(_info.get('host')in{'127.0.0.1','localhost'}and _info.get('port')not in{None,'55432'}and _info.get('dbname')==_info.get('user')=='cpu_qa'):
    raise RuntimeError('Activity tests must not connect to main/default PostgreSQL')

from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_keys or any(_actual.get(k)!=_info.get(k)for k in('host','port','dbname','user')):
    raise RuntimeError('Application DSN differs from explicit owned PostgreSQL')

from fastapi.testclient import TestClient
from . import activity,data_export,db,jobs,main
from .test_operations import environment

PG_IMAGE='sha256:d741b376874687de90374fd34f55c6b2760e8f7bd7e4ae5cd47f50757fc08cf8'


@pytest.fixture(autouse=True)
def owned_custody():
    path=Path(os.environ['TULSHE_VERIFY_PG_CUSTODY_FILE'])
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        assert(path.is_absolute()and path.resolve()==path and stat.S_ISREG(before.st_mode)
            and stat.S_IMODE(before.st_mode)==0o600 and before.st_uid==os.getuid()
            and before.st_nlink==1 and 0<before.st_size<=32768)
        raw=stream.read(32769);after=os.fstat(stream.fileno());linked=path.lstat()
        seal=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
        assert seal(before)==seal(after)==seal(linked)and len(raw)==before.st_size
    receipt=json.loads(raw)
    assert(receipt['ready']is True and receipt['main_database_touched']is False
        and receipt['observed_loopback_binding_verified']is True and receipt['image_id']==PG_IMAGE
        and re.fullmatch('[a-f0-9]{24}',receipt['nonce'])
        and receipt['name']=='tulshe-cpu-pg-'+receipt['nonce']
        and all(receipt[k]is False for k in('container_removed','volume_removed','network_removed'))
        and _info['port']==str(receipt['loopback_port'])
        and re.fullmatch('[a-f0-9]{64}',receipt['container_id'])
        and re.fullmatch('[0-9]+',receipt['system_identifier']))
    with db.transaction()as conn:
        conn.execute("SET LOCAL statement_timeout='5s'")
        row=conn.execute('SELECT current_database() database,current_user owner,'
            '(SELECT system_identifier::text FROM pg_control_system()) system_identifier').fetchone()
        assert row=={'database':'cpu_qa','owner':'cpu_qa','system_identifier':receipt['system_identifier']}


@pytest.fixture
def world(owned_custody,environment,monkeypatch):
    original=db.transaction
    @contextmanager
    def bounded():
        with original()as conn:
            conn.execute("SET LOCAL lock_timeout='2s'");conn.execute("SET LOCAL statement_timeout='5s'")
            yield conn
    monkeypatch.setattr(db,'transaction',bounded);monkeypatch.setattr(main,'transaction',bounded)
    client=TestClient(main.app)
    state=SimpleNamespace(client=client,headers=environment['headers'])
    def seed(*,state='completed',error=None,retention_days=7):
        project='activity_project_'+uuid4().hex;ident='job_'+uuid4().hex;quote='quote_'+uuid4().hex
        payload={'capability_id':'text-standard','mode':'text','model_id':'synthetic-text',
            'route':'fixture-vllm','release_id':'fixture-text-v1','price_version':'synthetic-price',
            'environment_profile':'cpu-dev','limits':{},'parameters':{},'retention_days':retention_days,
            'input':{'prompt':'Private synthetic input; never dispatched.','asset_ids':[]}}
        with bounded()as conn:
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,'workspaceA','Synthetic activity control')",(project,))
            conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'workspaceA','owner',%s,%s,now()+interval '1 hour')",(quote,project,db.jsonb(payload)))
            conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits,error) VALUES(%s,'workspaceA','owner',%s,%s,%s,%s,%s,%s,'released',0,%s)",
                (ident,project,quote,str(uuid4()),db.digest(ident),db.jsonb(payload),state,db.jsonb(error)if error else None))
        return ident
    state.seed=seed
    state.get=lambda ident:client.get('/v1/jobs/'+ident,headers=state.headers())
    state.events=lambda ident,after=0:client.get('/v1/jobs/'+ident+'/events?follow=false',headers={**state.headers(),'Last-Event-ID':ident+':'+str(after)})
    def exported(ident):
        with bounded()as conn:
            content,_=data_export.snapshot(conn,{'user_id':'owner','email':'owner@example.test','name':'owner'})
        return next(row for row in content['jobs']if row['id']==ident),[row for row in content['job_events']if row['job_id']==ident]
    state.exported=exported
    try:yield state
    finally:
        try:
            with bounded()as conn:
                for name in('credit_lots','reservations','journals','postings','inference_attempts','execution_leases','outbox'):
                    assert conn.execute('SELECT count(*) n FROM '+name).fetchone()['n']==0
        finally:client.close()


def row(ident='source_capture',status='running',**extra):
    return {'id':ident,'agent':'Research','label':'Capture approved sources','status':status,
        'summary':'Captured attributed evidence within the accepted source policy.',**extra}


def emit(ident,value):
    with db.transaction()as conn:return activity.emit(conn,ident,value)


def parse_events(response):
    assert response.status_code==200,response.text
    return [json.loads(line[6:])for line in response.text.splitlines()if line.startswith('data: ')]


def test_owned_global_cursor_snapshot_sse_replay_and_export_share_durable_activity(world):
    ident=world.seed();emit(ident,row('plan','planned'))
    with db.transaction()as conn:jobs.emit(conn,ident,'state',{'state':'completed'})
    emit(ident,row('plan','completed'));emit(ident,row('capture','completed',source_ids=['source_a']))
    public=world.get(ident);assert public.status_code==200,public.text
    value=public.json();assert value['event_cursor']==ident+':4'
    assert[(r['id'],r['sequence'],r['status'])for r in value['agent_activity']]==[('plan',3,'completed'),('capture',4,'completed')]
    replay=parse_events(world.events(ident));assert[e['sequence']for e in replay]==[1,2,3,4]
    assert[e['type']for e in replay]==['activity','state','activity','activity']
    assert all(e['data']['activity']['sequence']==e['sequence']for e in replay if e['type']=='activity')
    assert[e['sequence']for e in parse_events(world.events(ident,2))]==[3,4]
    assert parse_events(world.events(ident,4))==[]
    exported,events=world.exported(ident)
    assert exported['agent_activity']==value['agent_activity']
    assert[e['sequence']for e in events if e['type']=='activity']==[1,3,4]
    assert world.client.get('/v1/jobs/'+ident,headers=world.headers('other','workspaceB')).status_code==404


def test_owned_snapshot_keeps_latest_64_distinct_steps_without_deleting_event_history(world):
    ident=world.seed()
    for n in range(70):emit(ident,row('step_'+str(n),'completed'))
    emit(ident,row('step_69','completed',summary='Updated public summary of the same completed step.'))
    public=world.get(ident).json();rows=public['agent_activity']
    assert len(rows)==64 and len({r['id']for r in rows})==64
    assert[r['sequence']for r in rows]==[*range(7,70),71]
    assert rows[-1]['id']=='step_69'and rows[-1]['summary'].startswith('Updated public')
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM job_events WHERE job_id=%s',(ident,)).fetchone()['n']==71


@pytest.mark.parametrize('change',[{'reasoning':'Private hidden reasoning'}, {'summary':'x'*801},
    {'source_ids':['duplicate','duplicate']},{'status':'thinking'},{'tool_name':'x'*81}])
def test_owned_invalid_activity_never_consumes_cursor_or_persists_private_fields(world,change):
    ident=world.seed()
    with pytest.raises(ValueError):emit(ident,{**row(),**change})
    assert world.get(ident).json()['event_cursor']==ident+':0'
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM job_events WHERE job_id=%s',(ident,)).fetchone()['n']==0


@pytest.mark.parametrize('state,error',[('processing',None),('validating',{'code':'safety_review_required'}),
    ('failed',{'code':'safety_blocked'}),('cancelled',None),('partial',{'code':'safety_not_released'})])
def test_owned_required_safety_pending_or_rejected_activity_is_hidden_on_all_content_surfaces(world,state,error):
    ident=world.seed(state=state,error=error);emit(ident,row(status='completed'))
    assert world.get(ident).json()['agent_activity']==[]
    assert not[e for e in parse_events(world.events(ident))if e['type']=='activity']
    exported,events=world.exported(ident)
    assert exported['agent_activity']==[]and not[e for e in events if e['type']=='activity']
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM job_events WHERE job_id=%s',(ident,)).fetchone()['n']==1


def test_owned_completed_activity_becomes_visible_after_required_safety_publication(world):
    ident=world.seed(state='validating',error={'code':'safety_review_required'});emit(ident,row(status='completed'))
    assert world.get(ident).json()['agent_activity']==[]
    with db.transaction()as conn:conn.execute("UPDATE jobs SET state='completed',error=NULL WHERE id=%s",(ident,))
    assert len(world.get(ident).json()['agent_activity'])==1
    assert len([e for e in parse_events(world.events(ident))if e['type']=='activity'])==1


@pytest.mark.parametrize('reason',['expired','removed','withdrawn'])
def test_owned_activity_follows_retention_and_unsafe_release_withdrawal_without_erasing_charge_metadata(world,reason):
    ident=world.seed();emit(ident,row(status='completed'))
    with db.transaction()as conn:
        if reason=='expired':conn.execute("UPDATE jobs SET created_at=now()-interval '8 days' WHERE id=%s",(ident,))
        elif reason=='removed':conn.execute("UPDATE jobs SET payload=payload||'{\"content_removed\":true}'::jsonb WHERE id=%s",(ident,))
        else:conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('capability','text-standard',true,true,'safety','operator')")
    public=world.get(ident).json()
    assert public['agent_activity']==[]and public['charged_credits']==public['released_credits']==0
    assert public['error']['code']==('result_withdrawn'if reason=='withdrawn'else'job_content_expired')
    assert world.events(ident).status_code==(503 if reason=='withdrawn'else 410)
    exported,events=world.exported(ident)
    assert exported['agent_activity']==[]and exported['input']is None and events==[]
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM job_events WHERE job_id=%s',(ident,)).fetchone()['n']==1


@pytest.mark.parametrize('fault',['private-field','sequence','envelope'])
def test_owned_malformed_historical_activity_is_never_replayed_exported_or_used_in_snapshot(world,fault):
    ident=world.seed();value={**row(status='completed'),'sequence':1}
    if fault=='private-field':value['reasoning']='PRIVATE_REASONING_MUST_NOT_LEAK'
    elif fault=='sequence':value['sequence']=999
    data={'activity':value}
    if fault=='envelope':data['raw_tool_output']='PRIVATE_TOOL_BYTES_MUST_NOT_LEAK'
    with db.transaction()as conn:
        conn.execute('UPDATE jobs SET event_cursor=1 WHERE id=%s',(ident,))
        conn.execute("INSERT INTO job_events(job_id,sequence,type,data) VALUES(%s,1,'activity',%s)",(ident,db.jsonb(data)))
    assert world.get(ident).json()['agent_activity']==[]
    assert parse_events(world.events(ident))==[]
    exported,events=world.exported(ident)
    assert exported['agent_activity']==[]and events==[]
