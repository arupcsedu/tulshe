"""Actual API/PG framing boundaries; ready metadata is not public decode proof."""
from datetime import datetime,timedelta
from pathlib import Path
import json
from uuid import uuid4

import pytest


def source(h,*,foreign=False,audio=False):
    from services.api import assets
    from services.api.db import jsonb
    original=h.originals['master'] if audio else h.originals['stills'][0]
    workspace,project='framing_alpha',h.project
    with h.db.transaction() as conn:
        if foreign:
            workspace,project='framing_foreign','framing_foreign_project'
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Foreign framing','creator')",(workspace,))
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Foreign framing')",(project,workspace))
        value=assets.reserve_upload(conn,{'id':workspace,'plan':'creator'},
            {'project_id':project,**{k:original[k] for k in ['filename','mime_type','size_bytes','sha256']}},'http://127.0.0.1:1')
        row=conn.execute('SELECT * FROM assets WHERE id=%s',(value['asset']['id'],)).fetchone()
        path=assets.path_for(row);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(Path(original['path']).read_bytes());path.chmod(0o600)
        _,key,metadata=assets.persist_validated(row,path)
        metadata.update({k:original[k] for k in ['width','height'] if k in original})
        metadata['fixture_scope']='controlled-ready-source-no-decoder'
        if audio:metadata['manifest']={'duration_ms':4000}
        conn.execute("UPDATE assets SET object_key=%s,metadata=%s,status='ready' WHERE id=%s",(key,jsonb(metadata),row['id']))
    return row['id']


def timeline(ident,framing='omit'):
    clip={'asset_id':ident,'duration_ms':500}
    if framing!='omit':clip['framing']=framing
    return {'clips':[clip],'width':1024,'height':1024}


def save(h,value,revision=1):
    return h.client.put('/v1/projects/'+h.project+'/timeline',json={'base_revision':revision,'timeline':value})


def counts(h):
    with h.db.transaction() as conn:
        return {name:conn.execute(query).fetchone()['n'] for name,query in {
            'jobs':'SELECT count(*) n FROM jobs','held':'SELECT coalesce(sum(held),0) n FROM credit_lots',
            'attempts':'SELECT count(*) n FROM inference_attempts',
            'settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
            'outbox':'SELECT count(*) n FROM outbox','capacity':'SELECT count(*) n FROM job_capacity'}.items()}


BAD=[None,{}, {'x':0},{'y':500},{'x':-1,'y':500},{'x':500,'y':1001},
     {'x':True,'y':500},{'x':'0','y':500},{'x':1.5,'y':500},{'x':1.0,'y':500},
     {'x':0,'y':500,'other':0},[0,500]]


@pytest.mark.parametrize('bad',BAD)
def test_invalid_wire_cannot_change_revision_or_create_hold(studio,bad):
    h=studio;ident=source(h);before=counts(h)
    current=h.client.get('/v1/projects/'+h.project+'/timeline').json()
    response=save(h,timeline(ident,bad))
    assert response.status_code==422,response.text
    assert h.client.get('/v1/projects/'+h.project+'/timeline').json()==current
    assert counts(h)==before


@pytest.mark.parametrize('axis',['x','y'])
@pytest.mark.parametrize('anchor',[0,500,1000])
def test_strict_anchors_persist_in_public_snapshot_history_and_quote(studio,axis,anchor):
    h=studio;ident=source(h);framing={'x':500,'y':500};framing[axis]=anchor
    response=save(h,timeline(ident,framing));assert response.status_code==200,response.text
    saved=response.json();assert saved['timeline']['clips'][0]['framing']==framing
    history=h.client.get('/v1/projects/'+h.project+'/history').json()['items']
    assert next(v for v in history if v['revision']==saved['revision'])['snapshot']['timeline']['clips'][0]['framing']==framing
    quoted=h.client.post('/v1/projects/'+h.project+'/exports/quote',json={'format':'mp4','timeline_revision':saved['revision']})
    assert quoted.status_code==201,quoted.text
    q=quoted.json();assert q['input']['timeline']==saved['timeline']
    with h.db.transaction() as conn:assert conn.execute('SELECT payload FROM quotes WHERE id=%s',(q['id'],)).fetchone()['payload']==q
    assert counts(h)=={'jobs':0,'held':0,'attempts':0,'settlements':0,'outbox':0,'capacity':0}


def test_legacy_omission_reset_and_copy_preserve_omission(studio):
    h=studio;ident=source(h)
    first=save(h,timeline(ident)).json();assert 'framing' not in first['timeline']['clips'][0]
    second=save(h,timeline(ident,{'x':0,'y':1000}),first['revision']).json()
    explicit=h.client.post('/v1/projects/'+h.project+'/branches',json={'name':'Copied explicit framing','revision':second['revision']})
    assert explicit.status_code==201,explicit.text
    explicit_snapshot=h.client.get('/v1/projects/'+explicit.json()['id']+'/timeline').json()
    assert explicit_snapshot['timeline']['clips'][0]['framing']=={'x':0,'y':1000}
    third=save(h,timeline(ident),second['revision']).json();assert 'framing' not in third['timeline']['clips'][0]
    copied=h.client.post('/v1/projects/'+h.project+'/branches',json={'name':'Framing copied legacy'})
    assert copied.status_code==201,copied.text
    snapshot=h.client.get('/v1/projects/'+copied.json()['id']+'/timeline').json()
    assert 'framing' not in snapshot['timeline']['clips'][0] and counts(h)['held']==0


def test_original_quote_snapshot_conflict_and_expired_same_key_recovery(studio,monkeypatch):
    from services.api import jobs
    h=studio;ident=source(h);first=save(h,timeline(ident,{'x':0,'y':500})).json()
    quoted=h.client.post('/v1/projects/'+h.project+'/exports/quote',json={'format':'mp4','timeline_revision':first['revision']});assert quoted.status_code==201
    q=quoted.json();accepted=h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':'framing-original'});assert accepted.status_code==202,accepted.text
    ident=accepted.json()['id'];second=save(h,timeline(first['timeline']['clips'][0]['asset_id'],{'x':1000,'y':500}),first['revision']).json()
    conflict=save(h,timeline(first['timeline']['clips'][0]['asset_id']),first['revision']);assert conflict.status_code==409
    other=h.client.post('/v1/projects/'+h.project+'/exports/quote',json={'format':'mp4','timeline_revision':second['revision']}).json()
    before=counts(h)
    with monkeypatch.context() as clock:
        clock.setattr(jobs,'now',lambda:datetime.fromisoformat(q['expires_at'])+timedelta(seconds=1))
        replay=h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':'framing-original'});assert replay.status_code==202 and replay.json()['id']==ident
        wrong=h.client.post('/v1/jobs',json={'quote_id':other['id']},headers={'Idempotency-Key':'framing-original'});assert wrong.status_code==409 and wrong.json()['error']['code']=='idempotency_conflict'
    with h.db.transaction() as conn:
        assert conn.execute('SELECT payload FROM quotes WHERE id=%s',(q['id'],)).fetchone()['payload']==q
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s',(ident,)).fetchone()['payload']==q
    assert counts(h)==before
    cancelled=h.client.post('/v1/jobs/'+ident+'/cancel');assert cancelled.status_code==200 and cancelled.json()['released_credits']==5
    assert counts(h)=={'jobs':1,'held':0,'attempts':0,'settlements':1,'outbox':1,'capacity':1}


def test_foreign_source_is_rejected_before_saving_or_hold(studio):
    h=studio;ident=source(h,foreign=True)
    rejected=save(h,timeline(ident,{'x':0,'y':500}));assert rejected.status_code==422
    assert counts(h)=={'jobs':0,'held':0,'attempts':0,'settlements':0,'outbox':0,'capacity':0}


@pytest.mark.parametrize('withdrawal',['deleted','expired'])
def test_deleted_source_cannot_use_old_framed_quote_for_first_admission(studio,withdrawal):
    h=studio;ident=source(h);saved=save(h,timeline(ident,{'x':1000,'y':0})).json()
    quote=h.client.post('/v1/projects/'+h.project+'/exports/quote',json={'format':'mp4','timeline_revision':saved['revision']});assert quote.status_code==201
    if withdrawal=='deleted':assert h.client.delete('/v1/assets/'+ident).status_code==200
    else:
        with h.db.transaction() as conn:conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s",(ident,))
    before=counts(h)
    rejected=h.client.post('/v1/jobs',json={'quote_id':quote.json()['id']},headers={'Idempotency-Key':uuid4().hex});assert rejected.status_code==422
    assert counts(h)==before and before['held']==0


def test_audio_only_clip_refuses_visual_framing_before_revision_or_hold(studio):
    h=studio;ident=source(h,audio=True);before=counts(h)
    response=save(h,timeline(ident,{'x':0,'y':500}))
    assert response.status_code==422,response.text
    assert h.client.get('/v1/projects/'+h.project+'/timeline').json()['revision']==1
    assert counts(h)==before
