"""Owned CPU PostgreSQL LTX admission/source boundaries; no native generation.

Root executes this only with a fresh nonce-owned PostgreSQL custody receipt.
The native health and scanner facts are synthetic, explicitly in memory. These
tests do not qualify LTX inference, model quality, moderation or GPU behavior.
"""
from copy import deepcopy
from datetime import timedelta
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

if os.getenv('TULSHE_LTX_OWNED_TEST')!='1':
    pytest.skip('Explicit owned LTX admission test opt-in required',allow_module_level=True)
if os.getenv('TULSHE_JOB_ACTIVITY_OWNED_TEST')!='1':
    raise RuntimeError('The standard owned activity custody guard must be enabled')

# Reject main/default DSNs before importing a fixture that can create a schema.
from .test_job_activity_owned import owned_custody
from .test_operations import environment
from . import assets,billing,conditioning,db,identity,jobs,routing,safety
from services.workers.gpu_policy import physical_device
from services.workers.media.native import conditioned_registry as registry
from services.workers.media.native.conditioned import TARGETS

TARGET='ltx25-audio'
CAPABILITY='video-ltx25-audio'


@pytest.fixture(autouse=True)
def root_owned_custody(owned_custody):
    pass


@pytest.fixture
def ltx_world(environment,monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setenv('TULSHE_MODEL_PREPARATION_ENABLED','0')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','policy-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','scanner-v1')
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:
        safety.Decision('allow','synthetic-owned-ltx','policy-v1','scanner-v1',True))
    profile=registry.profile_for(TARGET);spec=TARGETS[TARGET]
    health={'ready':True,'target':TARGET,'capability_id':CAPABILITY,
        'model_id':spec['model_id'],'upstream_revision':spec['revision'],
        'native_source_revision':spec['source_revision'],'release_id':profile['release_id'],
        'checkpoint_digest':profile['checkpoint_digest'],
        'adapter_digest':registry.expected_adapter_digest(TARGET),
        'runtime_image_digest':'sha256:'+'c'*64,'resource_pool_id':'gpu-image',
        'physical_device':4,'logical_device':0,'width':768,'height':512,
        'frame_count':121,'frame_rate':24,'max_execution_seconds':3000,
        'environment_profile':'gpu-staging','qualified':False,'synthetic':False}
    state=SimpleNamespace(env=environment,health=health)
    monkeypatch.setattr(registry,'status',lambda target,**_kw:
        deepcopy(state.health)if target==TARGET else {})
    with db.transaction()as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('ltx_projectA','workspaceA','Synthetic LTX boundaries'),('ltx_projectB','workspaceB','Synthetic foreign LTX source')")
        for ident,workspace,project,mime,meta in [
            ('ltx_masterA','workspaceA','ltx_projectA','audio/wav',{'probe':{'format':{'duration':'8.0'},'streams':[{'codec_type':'audio','codec_name':'pcm_s16le','sample_rate':'48000','channels':2}]}}),
            ('ltx_masterB','workspaceB','ltx_projectB','audio/wav',{'probe':{'format':{'duration':'8.0'},'streams':[{'codec_type':'audio','codec_name':'pcm_s16le','sample_rate':'48000','channels':2}]}}),
            ('ltx_imageA','workspaceA','ltx_projectA','image/png',{'width':768,'height':512}),
        ]:
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,100,%s,%s,%s,%s)",
                (ident,workspace,project,ident,mime,'a'*64,workspace+'/'+ident,db.jsonb(meta),db.now()+timedelta(days=1)))
        billing.grant(conn,'workspaceA','allowance',1000,'synthetic-ltx-fixture-funding')
    state.body={'project_id':'ltx_projectA','capability_id':CAPABILITY,
        'mode_group':'video','task_type':'video','selection':'explicit',
        'input':{'prompt':'An original synthetic geometric scene follows the supplied rhythm.',
                 'asset_ids':[],'master_asset_id':'ltx_masterA','master_offset_ms':1000},
        'parameters':{'duration_seconds':5,'seed':42}}
    state.user={'user_id':'owner','token_hash':identity.token_hash(environment['sessions']['owner']['token'])}
    def workspace(conn):return conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
    state.workspace=workspace
    def quote(body=None):
        with db.transaction()as conn:return jobs.quote(conn,workspace(conn),state.user,deepcopy(state.body if body is None else body))
    state.quote=quote
    return state


def no_admission_or_hold():
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0


def test_owned_ltx_quote_is_explicit_source_bound_and_has_no_inference_or_hold(ltx_world):
    world=ltx_world;q=world.quote()
    assert q['capability_id']==CAPABILITY and q['route']=='native-conditioned-video'
    assert q['routing']['selection']=='explicit'and q['conditioning']['target']==TARGET
    assert q['conditioning']['model_conditions_on_audio']is True
    assert q['conditioning_refs']['master']['asset_id']=='ltx_masterA'
    assert q['conditioning_refs']['master_offset_ms']==1000 and q['conditioning_refs']['duration_ms']==5000
    assert q['conditioning_refs']['master']['sha256']=='a'*64
    assert q['checkpoint_digest']==world.health['checkpoint_digest']
    assert q['conditioning_adapter_digest']==world.health['adapter_digest']
    assert q['runtime_image_digest']==world.health['runtime_image_digest']
    from services.workers.media.native.conditioned_protocol import settings
    accepted=settings(TARGET,q['input']['prompt'],q['parameters'])
    assert accepted['num_inference_steps']==30 and accepted['width']==768 and accepted['height']==512
    assert q['parameters']==world.body['parameters'] # Original explicit input/digest stays unchanged.
    assert physical_device(q,'two-a100')==4 and conditioning.accepted_execution_seconds(q)==3000
    assert q['max_credits']>0
    cap=next(c for c in registry.capabilities('creator',30,health={TARGET:world.health})if c['id']==CAPABILITY)
    assert cap['available']is True and cap['qualified']is False and cap['auto_eligible']is False
    with pytest.raises(HTTPException)as denied:
        routing.resolve([cap],{'capability_id':'auto','selection':'auto','mode_group':'video','task_type':'video','difficulty':'standard','input':{'prompt':'A synthetic video'}})
    assert denied.value.status_code==503 and denied.value.detail['code']=='route_unavailable'
    no_admission_or_hold()


@pytest.mark.parametrize('changes',[
    {'master_asset_id':None},
    {'master_asset_id':'ltx_masterB'},
    {'master_asset_id':'missing_master'},
    {'reference_asset_id':'ltx_imageA'},
    {'master_offset_ms':4000},
    {'asset_ids':['ltx_masterA']},
    {'lyrics':'This field must not silently disappear.'},
])
def test_owned_ltx_invalid_or_cross_workspace_conditioning_never_reserves(ltx_world,changes):
    world=ltx_world;body=deepcopy(world.body);body['input'].update(changes)
    with db.transaction()as conn,pytest.raises(HTTPException)as denied:
        jobs.validate_quote(conn,world.workspace(conn),body)
    assert denied.value.status_code==422
    no_admission_or_hold()


@pytest.mark.parametrize('mutation',[
    {'mime_type':'audio/mpeg'},
    {'metadata':{'probe':{'format':{'duration':'4.9'},'streams':[{'codec_type':'audio','codec_name':'pcm_s16le','sample_rate':'48000','channels':2}]}}},
    {'metadata':{'probe':{'format':{'duration':'8'},'streams':[{'codec_type':'audio','codec_name':'pcm_f32le','sample_rate':'48000','channels':2}]}}},
    {'status':'deleted'},
    {'expired':True},
])
def test_owned_ltx_requires_ready_complete_supported_master_before_quote(ltx_world,mutation):
    world=ltx_world
    with db.transaction()as conn:
        if 'mime_type'in mutation:conn.execute("UPDATE assets SET mime_type=%s WHERE id='ltx_masterA'",(mutation['mime_type'],))
        if 'metadata'in mutation:conn.execute("UPDATE assets SET metadata=%s WHERE id='ltx_masterA'",(db.jsonb(mutation['metadata']),))
        if 'status'in mutation:conn.execute("UPDATE assets SET status=%s WHERE id='ltx_masterA'",(mutation['status'],))
        if mutation.get('expired'):conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id='ltx_masterA'")
    with pytest.raises(HTTPException)as denied:world.quote()
    assert denied.value.status_code==422
    no_admission_or_hold()


@pytest.mark.parametrize('changed',['source_expiry','source_hash','runtime_image'])
def test_owned_ltx_admission_refuses_changed_original_source_or_runtime(ltx_world,changed):
    world=ltx_world;q=world.quote()
    if changed=='runtime_image':world.health['runtime_image_digest']='sha256:'+'d'*64
    else:
        with db.transaction()as conn:
            if changed=='source_expiry':conn.execute("UPDATE assets SET expires_at=expires_at-interval '1 hour' WHERE id='ltx_masterA'")
            else:conn.execute("UPDATE assets SET checksum=%s WHERE id='ltx_masterA'",('b'*64,))
    with db.transaction()as conn,pytest.raises(HTTPException)as denied:
        jobs.admit(conn,world.workspace(conn),world.user,q['id'],'ltx-immutable-'+uuid4().hex)
    assert denied.value.status_code==409
    assert denied.value.detail['code']in{'conditioning_changed','release_withdrawn'}
    no_admission_or_hold()


def test_owned_ltx_source_deletion_revokes_recorded_derivative(ltx_world):
    with db.transaction()as conn:
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES('ltx_derived','workspaceA','ltx_projectA','ready','derived.mp4','video/mp4',100,%s,'workspaceA/ltx_derived',%s,now()+interval '1 day')",
            ('b'*64,db.jsonb({'manifest':{'source_assets':[{'asset_id':'ltx_masterA','sha256':'a'*64}]}})))
        removed=assets.tombstone(conn,'workspaceA','ltx_masterA')
        assert {row['id']for row in removed}=={'ltx_masterA','ltx_derived'}
    no_admission_or_hold()


def test_owned_ltx_queued_cancel_releases_one_hold_without_any_native_attempt(ltx_world):
    world=ltx_world;q=world.quote();key='ltx-no-dispatch-'+uuid4().hex
    with db.transaction()as conn:
        job=jobs.admit(conn,world.workspace(conn),world.user,q['id'],key)
        assert job['state']=='queued'and job['charge_state']=='reserved'
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
        jobs.terminal(conn,'workspaceA',job['id'],'cancelled')
    with db.transaction()as conn:
        row=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        assert row['state']=='cancelled'and row['charged_credits']==0 and row['released_credits']==q['max_credits']
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
