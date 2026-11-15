"""Real PostgreSQL/ASGI integration; scanner decisions are explicit test doubles."""
import base64,hashlib,json,time
from pathlib import Path
from uuid import uuid4
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import psycopg
import pytest
from services.api import safety,worker
from q0.test_ledger_integration import reconcile


def scanner(monkeypatch,*,input='allow',output='review',upload='allow'):
    monkeypatch.setenv('TULSHE_SAFETY_MODE','required')
    phases=[]
    def scan(*args,phase,**kwargs):
        phases.append(phase);status={'input':input,'output':output,'upload':upload}[phase]
        return safety.Decision(status,'allowed' if status=='allow' else 'manual_review' if status=='review' else 'safety_block','qa-policy-v1','qa-scanner-v1',True)
    monkeypatch.setattr(safety,'scan',scan)
    return phases


def resolve(harness,case,decision='allow',**kwargs):
    return harness.client.post('/internal/operations/safety/'+case+'/resolve',json={'decision':decision,'reason':'Independent synthetic reviewer decision with recorded evidence.','evidence_id':'q19-evidence-v1'},**kwargs)


def upload(harness,payload=b'Q19 private immutable artifact marker.',project=None):
    project=project or harness.project();reservation=harness.client.post('/v1/assets/uploads',json={'project_id':project['id'],'filename':'synthetic-private.txt','mime_type':'text/plain','size_bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()})
    assert reservation.status_code==201,reservation.text
    value=reservation.json();put=harness.client.put(value['upload_url'],content=payload,headers=value['headers']);assert put.status_code==200,put.text
    complete=harness.client.post('/v1/assets/'+value['asset']['id']+'/complete',json={});assert complete.status_code==200,complete.text
    return complete.json()


def events(harness,ident):
    response=harness.client.get('/v1/jobs/'+ident+'/events?follow=false')
    assert response.status_code==200,response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]


def test_input_review_persists_without_quote_or_hold_and_approval_is_exactly_bound(isolated,monkeypatch):
    h=isolated;scanner(monkeypatch,input='review');project=h.project();before=h.client.get('/v1/billing/credits').json()
    response=h.quote(project,prompt='Q19 input requiring review, retained only as a synthetic test.')
    assert response.status_code==422,response.text
    case=response.json()['error']['details']['case_id'];assert case
    assert h.client.get('/v1/safety/cases/'+case).json()['phase']=='input'
    with h.db() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes WHERE workspace_id=%s',(h.workspace_id,)).fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0
    assert h.client.get('/v1/billing/credits').json()==before
    _,_,foreign=h.new_actor();assert h.client.get('/v1/safety/cases/'+case,headers=foreign).status_code==404
    reason='Independent private appeal text must be encrypted at rest.'
    assert h.client.post('/v1/safety/cases/'+case+'/appeal',json={'reason':reason}).status_code==200
    assert h.client.post('/v1/safety/cases/'+case+'/appeal',json={'reason':reason}).json()['duplicate'] is True
    with h.db() as conn:
        stored=conn.execute('SELECT reason_ciphertext FROM safety_case_events WHERE case_id=%s',(case,)).fetchall()
        assert all(reason not in str(row) for row in stored)
    assert resolve(h,case).status_code==200
    approved=h.quote(project,prompt='Q19 input requiring review, retained only as a synthetic test.');assert approved.status_code==201,approved.text
    changed=h.quote(project,prompt='Different input cannot reuse a prior approval.');assert changed.status_code==422,changed.text


@pytest.mark.parametrize('disposition',['allow','block','expire'])
def test_required_text_is_held_encrypted_and_resolution_never_reinfers(isolated,monkeypatch,disposition):
    h=isolated;phases=scanner(monkeypatch);job=h.queued();worker.execute(job)
    held=h.client.get('/v1/jobs/'+job['id']).json()
    assert held['state']=='validating' and held['result'] is None and held['output_text']==''
    case=held['error']['details']['case_id'];assert h.client.get('/v1/billing/credits').json()['held_credits']==20
    assert not {'token','result','terminal'}&{event['type'] for event in events(h,job['id'])}
    with h.db() as conn:
        encrypted=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
        assert encrypted and 'Welcome' not in str(encrypted) and 'private synthetic' not in str(encrypted)
    def forbidden(*args,**kwargs):raise AssertionError('Reviewer resolution attempted a second generation')
    monkeypatch.setattr(worker,'execute',forbidden)
    if disposition=='expire':
        with h.db() as conn:
            conn.execute("UPDATE safety_cases SET expires_at=now()-interval '1 second' WHERE id=%s",(case,))
            assert safety.expire_cases(conn)==1
    else:
        released=resolve(h,case,disposition);assert released.status_code==200,released.text
        assert resolve(h,case,disposition).status_code==200
    current=h.client.get('/v1/jobs/'+job['id']).json()
    if disposition=='allow':
        assert current['state']=='completed' and current['charged_credits']==20
        assert current['result']['text']==current['output_text'] and current['output_text']
        assert ''.join(e['data']['text'] for e in events(h,job['id']) if e['type']=='token')==current['output_text']
    else:
        assert current['state']=='failed' and current['charged_credits']==0 and current['released_credits']==20
        assert current['output_text']=='' and current['result'] is None
    with h.db() as conn:
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
    assert phases.count('output')==1
    reconcile(h.dsn,h.workspace_id)


def test_ops_requires_service_identity_current_staff_and_stepup(isolated):
    h=isolated;body={'scope':'capability','resource_id':'text-standard','paused':True,'unsafe':False,'reason_code':'maintenance'}
    assert h.client.put('/internal/operations/controls',json=body,headers={'X-Operations-Token':''}).status_code==401
    user,_,unprivileged=h.new_actor(member=True)
    assert h.client.put('/internal/operations/controls',json=body,headers=unprivileged).status_code==403
    new=h.client.post('/v1/auth/dev-session',json={'user_id':h.user_id}).json()
    assert h.client.put('/internal/operations/controls',json=body,headers={'Authorization':'Bearer '+new['token']}).status_code==403
    with h.db() as conn:conn.execute('UPDATE users SET is_staff=false WHERE id=%s',(h.user_id,))
    assert h.client.put('/internal/operations/controls',json=body).status_code==403


def test_two_identical_uploads_have_separate_review_bindings(isolated,monkeypatch):
    h=isolated;scanner(monkeypatch,upload='review');project=h.project();first,second=upload(h,project=project),upload(h,project=project)
    assert first['state']==second['state']=='scanning'
    assert first['safety_case_id']!=second['safety_case_id']
    assert resolve(h,first['safety_case_id']).status_code==200
    assert h.client.get('/v1/assets/'+first['id']).json()['state']=='ready'
    assert h.client.get('/v1/assets/'+second['id']).json()['state']=='scanning'
    assert h.client.get('/v1/assets/'+second['id']+'/download').status_code==409
    assert resolve(h,second['safety_case_id']).status_code==200
    assert h.client.get('/v1/assets/'+second['id']).json()['state']=='ready'


def test_ciphertext_signature_and_session_bound_download_revocation(isolated):
    h=isolated;payload=b'Q19 independently verified private immutable artifact.';asset=upload(h,payload)
    with h.db() as conn:row=conn.execute('SELECT * FROM assets WHERE id=%s',(asset['id'],)).fetchone()
    from services.api.assets import path_for
    raw=path_for(row).read_bytes();assert raw.startswith(b'TULSHEE1') and payload not in raw
    assert row['metadata']['encryption']['plaintext_sha256']==hashlib.sha256(payload).hexdigest()
    manifest=h.client.get('/v1/assets/'+asset['id']+'/manifest');assert manifest.status_code==200,manifest.text
    public=h.client.get('/v1/artifact-signing-key').json()['keys'][0]
    key=Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(public['x']+'='*(-len(public['x'])%4)))
    signed=manifest.json()['signed_manifest'];decoded=jwt.decode(signed,key,algorithms=['EdDSA'],audience='tulshe-artifact-manifest',issuer='tulshe-artifacts-v1')
    assert decoded['sub']==asset['id'] and decoded['asset']['sha256']==asset['sha256']
    parts=signed.split('.');tampered=parts[0]+'.'+base64.urlsafe_b64encode(json.dumps({**decoded,'sub':'another-asset'}).encode()).rstrip(b'=').decode()+'.'+parts[2]
    with pytest.raises(jwt.InvalidSignatureError):jwt.decode(tampered,key,algorithms=['EdDSA'],audience='tulshe-artifact-manifest')
    link=h.client.get('/v1/assets/'+asset['id']+'/download').json()['url']
    assert h.client.get(link).content==payload and list(h.clear_root.iterdir())==[]
    assert h.client.post('/v1/auth/logout').status_code==200
    assert h.client.get(link).status_code==403


def test_ciphertext_corruption_is_not_delivered_and_plaintext_temp_is_removed(isolated):
    h=isolated;asset=upload(h);link=h.client.get('/v1/assets/'+asset['id']+'/download').json()['url']
    from services.api.assets import path_for
    with h.db() as conn:row=conn.execute('SELECT * FROM assets WHERE id=%s',(asset['id'],)).fetchone()
    path=path_for(row);raw=bytearray(path.read_bytes());raw[-10]^=1;path.write_bytes(raw)
    assert h.client.get(link).status_code==404
    assert list(h.clear_root.iterdir())==[]


def test_unsafe_control_masks_published_history_events_and_asset_links(isolated):
    h=isolated;job=h.queued('speech-standard');worker.execute(job)
    finished=h.client.get('/v1/jobs/'+job['id']).json();assert finished['state']=='completed',finished
    asset=finished['result']['assets'][0];link=h.client.get('/v1/assets/'+asset['asset_id']+'/download').json()['url'];assert h.client.get(link).status_code==200
    control=h.client.put('/internal/operations/controls',json={'scope':'capability','resource_id':'speech-standard','paused':True,'unsafe':True,'expires_minutes':None,'reason_code':'safety'})
    assert control.status_code==200,control.text
    masked=h.client.get('/v1/jobs/'+job['id']).json()
    assert masked['result'] is None and masked['output_text']=='' and masked['charged_credits']==60 and masked['error']['code']=='result_withdrawn'
    listed=h.client.get('/v1/jobs').json()['items'][0];assert listed['result'] is None
    project_assets=h.client.get('/v1/projects/'+finished['project_id']+'/assets')
    assert project_assets.status_code==200 and asset['asset_id'] not in [item['id'] for item in project_assets.json()['items']],project_assets.text
    for suffix in ['','/download','/manifest']:assert h.client.get('/v1/assets/'+asset['asset_id']+suffix).status_code==503
    assert h.client.get(link).status_code==503
    assert h.client.get('/v1/jobs/'+job['id']+'/events?follow=false').status_code==503


def test_stale_financial_writer_cannot_admit_or_settle_after_promotion(isolated,monkeypatch):
    h=isolated
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED','1');monkeypatch.setenv('TULSHE_WRITER_CELL','qa-active');monkeypatch.setenv('TULSHE_WRITER_EPOCH','5')
    with h.db() as conn:conn.execute("UPDATE operations_writer_fence SET active_cell='qa-active',epoch=5,lease_until=now()+interval '5 minutes' WHERE id=1")
    job=h.queued();quoted=h.quote();assert quoted.status_code==201,quoted.text
    promoted=h.client.post('/internal/operations/writer/promote',json={'active_cell':'qa-next','expected_epoch':5,'minutes':5});assert promoted.status_code==200,promoted.text
    rejected=h.client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':'q19-fenced-'+uuid4().hex})
    assert rejected.status_code==503,rejected.text
    cancelled=h.client.post('/v1/jobs/'+job['id']+'/cancel');assert cancelled.status_code==503,cancelled.text
    assert h.client.get('/v1/jobs/'+job['id']).json()['charge_state']=='reserved'
    monkeypatch.setenv('TULSHE_WRITER_CELL','qa-next');monkeypatch.setenv('TULSHE_WRITER_EPOCH','6')
    assert h.client.post('/v1/jobs/'+job['id']+'/cancel').json()['charge_state']=='released'
    reconcile(h.dsn,h.workspace_id)


def test_recursive_derivative_tombstones_revoke_all_descendant_urls(isolated):
    h=isolated;assets=[upload(h,payload=f'Q19 immutable lineage node{index}'.encode()) for index in range(3)]
    with h.db() as conn:
        conn.execute("UPDATE assets SET metadata=metadata||jsonb_build_object('manifest',jsonb_build_object('source_assets',jsonb_build_array(jsonb_build_object('asset_id',%s::text)))) WHERE id=%s",(assets[0]['id'],assets[1]['id']))
        conn.execute("UPDATE assets SET metadata=metadata||jsonb_build_object('manifest',jsonb_build_object('master',jsonb_build_object('asset_id',%s::text))) WHERE id=%s",(assets[1]['id'],assets[2]['id']))
    links=[h.client.get('/v1/assets/'+asset['id']+'/download').json()['url'] for asset in assets]
    assert all(h.client.get(link).status_code==200 for link in links)
    deleted=h.client.delete('/v1/assets/'+assets[0]['id']);assert deleted.status_code==200,deleted.text
    for asset,link in zip(assets,links):
        assert h.client.get('/v1/assets/'+asset['id']).status_code==404
        assert h.client.get(link).status_code==404
    with h.db() as conn:assert conn.execute("SELECT count(*) n FROM assets WHERE status='deleted'").fetchone()['n']==3


def test_key_rotation_preserves_old_artifacts_but_rejects_cross_tenant_context(isolated,tmp_path):
    from services.api import crypto,assets
    h=isolated;first=upload(h,payload=b'Q19 old-key artifact')
    with h.db() as conn:old=conn.execute('SELECT * FROM assets WHERE id=%s',(first['id'],)).fetchone()
    initial=old['metadata']['encryption']['key_id'];rotation=crypto.configured().rotate();assert rotation['active_key_id']!=initial
    second=upload(h,payload=b'Q19 new-key artifact')
    with h.db() as conn:new=conn.execute('SELECT * FROM assets WHERE id=%s',(second['id'],)).fetchone()
    assert new['metadata']['encryption']['key_id']==rotation['active_key_id']
    with pytest.raises(crypto.EncryptionError):crypto.decrypt_file(assets.path_for(old),tmp_path/'wrong-context',context='artifact:another-workspace:'+old['id'])
    assert not (tmp_path/'wrong-context').exists()
    for asset,payload in [(first,b'Q19 old-key artifact'),(second,b'Q19 new-key artifact')]:
        link=h.client.get('/v1/assets/'+asset['id']+'/download').json()['url'];assert h.client.get(link).content==payload
    assert list(h.clear_root.iterdir())==[]


def test_membership_removal_revokes_an_already_issued_download_link(isolated):
    h=isolated;asset=upload(h);link=h.client.get('/v1/assets/'+asset['id']+'/download').json()['url']
    assert h.client.get(link).status_code==200
    with h.db() as conn:conn.execute('DELETE FROM memberships WHERE workspace_id=%s AND user_id=%s',(h.workspace_id,h.user_id))
    assert h.client.get(link).status_code==403


def test_private_runtime_purge_is_retryable_and_stores_only_error_class(isolated,monkeypatch):
    from services.api import runtime_cleanup
    from services.workers.image import client
    h=isolated;job=h.queued();assert h.client.post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    with h.db() as conn:conn.execute("INSERT INTO runtime_purges(job_id,workspace_id,route) VALUES(%s,%s,'native-diffusers-image')",(job['id'],h.workspace_id))
    calls=[]
    def remove(request_id,workspace_id,**kwargs):
        calls.append((request_id,workspace_id))
        if len(calls)==1:raise RuntimeError('Sensitive private upstream body must not be retained')
        return True
    monkeypatch.setattr(client,'purge_image',remove)
    assert runtime_cleanup.cleanup()==0
    with h.db() as conn:
        row=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
        assert row['state']=='pending' and row['attempts']==1 and row['last_error_class']=='RuntimeError'
        assert 'Sensitive' not in str(row)
    assert runtime_cleanup.cleanup()==1 and runtime_cleanup.cleanup()==0
    with h.db() as conn:assert conn.execute('SELECT state,attempts,last_error_class FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()=={'state':'done','attempts':2,'last_error_class':None}
    assert calls==[(job['id'],h.workspace_id)]*2


def test_operations_metrics_are_private_and_never_label_tenant_or_prompt_identity(isolated):
    h=isolated;job=h.queued()
    assert h.client.get('/internal/operations/metrics',headers={'X-Operations-Token':''}).status_code==401
    response=h.client.get('/internal/operations/metrics');assert response.status_code==200,response.text
    for private in [h.workspace_id,h.user_id,job['id'],job['payload']['input']['prompt']]:assert private not in response.text
    assert 'tulshe_wallet_projection_drift 0' in response.text and 'tulshe_unbalanced_journals 0' in response.text
    assert 'queue="unknown"' in response.text
