"""PREPARED owned PostgreSQL controls; root alone executes disposable SQL.

The imported fixture's importer, adapter resolver and native readiness are
explicit synthetic seams. Actual HTTP admission, immutable SQL bindings,
ordinary wallet grants, idempotency and delegation use production code. No
agent, provider, GPU, Docker, actual weights or generated media is exercised.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib

import psycopg
import pytest

from . import billing, db, safety, model_lab as lab, model_lab_production as production
from . import model_lab_private_video_preview as preview
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary
from .test_model_lab_production_owned import approved, private


pytestmark=pytest.mark.parametrize('approved',[{
    'agent_scope':'private-serving-v1','agent_capability_id':'text-qwen35-9b',
    'budget':630,'credits':0,
}],indirect=True)

UUID='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'
GPU4_UUID='GPU-12345678-1234-1234-1234-123456789abc'
SCHEMA_URL='/v1/model-lab/private-video-preview/schema'
CREATE_URL='/v1/model-lab/private-video-previews'


@pytest.fixture
def preview_fixture(approved,request):
    """NEW source identity; never mutate the already registered legacy pair."""
    env=approved['env'];source=deepcopy(approved['document']['approved_pairs'][0])
    # Explicit synthetic scanner seam: no provider, moderation qualification or
    # network. The real check_input/record/admission transaction still executes.
    scan_calls=[]
    def synthetic_scan(*args,**kwargs):
        scan_calls.append((args,kwargs))
        return safety.Decision('allow','synthetic-private-preview','policy-v1','scanner-v1',True)
    env['monkeypatch'].setattr(safety,'scan',synthetic_scan)
    # Explicit synthetic metadata seam. These descriptors are test-only hashes,
    # not actual parser/tokenizer qualification or native evidence.
    from services.model_lab import preview_decisions
    decision_state={'available':True,'profiles':{'schema_version':preview.DECISION_SCHEMA,'stages':{
        action:{**{k:preview_decisions.preset(action)[k]for k in ['preset_id','schema_sha256','tokenizer_policy_sha256']},
                'output_profile_sha256':db.digest({'synthetic_fixture_only':action,'native_qualification':False})}
        for action in ['execute','complete']}}}
    def synthetic_decision_metadata():
        if not decision_state['available']:raise ValueError('SYNTHETIC_DECISION_PROFILE_WITHDRAWN')
        return deepcopy(decision_state['profiles'])
    env['monkeypatch'].setattr(preview,'decision_profiles',synthetic_decision_metadata)
    option=getattr(request,'param',630)
    if type(option)is dict:
        assert set(option)=={'device','credits'}
        device=option['device'];credits=option['credits']
    else:device=0;credits=option
    assert type(device)is int and device in{0,4}
    uuid=UUID if device==0 else GPU4_UUID
    source['id']='synthetic-gpu'+str(device)+'-preview-source'
    source['label']='Synthetic GPU'+str(device)+' source for preview admission, no native execution'
    runtime={**approved['document']['runtime'],'physical_device':device,'gpu_uuid':uuid}
    approved['document']['runtime']=runtime
    approved['document']['approved_pairs']=[source]
    private(approved['path'],approved['document'])
    env['monkeypatch'].setattr(production,'native_readiness',lambda:{
        'available':True,**runtime,'physical_uuid':uuid})
    with db.transaction()as conn:
        production.register_approved_pair(conn,source['id'],workspace_id='workspaceA',operator_id='operator')
        source_rows=conn.execute('SELECT * FROM model_lab_production_pairs ORDER BY approved_pair_id').fetchall()
        assert type(credits)is int and credits>0
        billing.grant(conn,'workspaceA','allowance',credits,'owned-private-preview-canonical-funding')
    profile={'id':'synthetic-preview-profile','label':'Tulshe private preview (synthetic control)',
             'workspace_id':'workspaceA','source_approved_pair_id':source['id'],
             'limits':deepcopy(preview.LIMITS)}
    document={'schema_version':preview.SCHEMA,'enabled':True,
              'authority_source_digest':preview.source_digest(),'profiles':[profile]}
    path=private(env['tmp']/'preview-authority.json',document)
    env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PRIVATE_PREVIEW_CONFIG',str(path))
    return {'approved':approved,'env':env,'source':source,'source_rows':source_rows,
            'document':document,'path':path,'profile':profile,'credits':credits,'scan_calls':scan_calls,
            'decision_state':decision_state,'device':device,'gpu_uuid':uuid}


def checksum(fixture):
    return hashlib.sha256(fixture['path'].read_bytes()).hexdigest()


def request_body(fixture,key='custom-preview-one',duration=20,**overrides):
    return {'request_id':key,'profile_id':fixture['profile']['id'],'expected_head_epoch':1,
        'expected_profile_sha256':checksum(fixture),
        'prompt':'An original geometric character walks across a sunlit studio as the camera gently tracks left.',
        'duration_seconds':duration,**overrides}


def create_preview(fixture,key='custom-preview-one',duration=20,*,user='operator',
                   workspace='workspaceA',body=None,**overrides):
    env=fixture['env']
    return env['client'].post(CREATE_URL,headers={**env['headers'](user,workspace),'Idempotency-Key':key},
        json=body if body is not None else request_body(fixture,key,duration,**overrides))


def no_child_effects(conn):
    for table in ['jobs','model_lab_agent_calls','model_lab_native_actions',
                  'model_lab_versions','inference_attempts']:
        assert conn.execute('SELECT count(*)AS n FROM '+table).fetchone()['n']==0
    assert conn.execute('SELECT coalesce(sum(held),0)AS n FROM credit_lots').fetchone()['n']==0


def unstarted(conn):
    no_child_effects(conn)
    assert conn.execute('SELECT count(*)AS n FROM model_lab_experiments').fetchone()['n']==0
    assert conn.execute('SELECT count(*)AS n FROM model_lab_private_video_previews').fetchone()['n']==0


def row_for(conn,ident):
    return conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ident,)).fetchone()


def test_preview_schema_is_scoped_and_exposes_controls_without_native_or_paths(preview_fixture):
    f=preview_fixture;env=f['env']
    response=env['client'].get(SCHEMA_URL,headers=env['headers']('operator'))
    assert response.status_code==200,response.text
    value=response.json();assert value['schema_version']=='ltx-private-video-preview-ui-v1'
    assert value['authorization']['can_create']is True
    assert len(value['profiles'])==1
    profile=value['profiles'][0]
    assert profile['id']==f['profile']['id'] and profile['profile_digest']==checksum(f)
    assert profile['parameters']=={'resolution':'480p','aspect_ratio':'16:9','seed':42,'num_inference_steps':30}
    assert profile['limits']==preview.LIMITS
    assert profile['pricing']=={'credits_per_video':225,'agent_credits':180}
    assert profile['quality_qualified']is False
    assert all(text not in response.text for text in ['adapter_store','never-loaded.safetensors','license_attestation','/private/'])
    owner=env['client'].get(SCHEMA_URL,headers=env['headers']('owner'))
    assert owner.status_code==200 and owner.json()['authorization']['can_create']is False
    foreign=env['client'].get(SCHEMA_URL,headers=env['headers']('other','workspaceB'))
    assert foreign.status_code==200 and foreign.json()['profiles']==[]
    with db.transaction()as conn:unstarted(conn)


@pytest.mark.parametrize('duration',[20,25,30])
def test_actual_http_admission_freezes_one_custom_parent_and_exact_both_commands(preview_fixture,duration):
    f=preview_fixture;body=request_body(f,duration=duration)
    response=create_preview(f,duration=duration,body=body)
    assert response.status_code==201,response.text
    value=response.json();assert value['operation']=='production_evaluation'
    assert value['status']=='queued' and value['candidate_version_id']is None
    assert len(value['agents'])==7 and value['production_jobs']['jobs']=={}
    assert value['release_gate']['qualified']is False
    assert value['credit_usage']['ceiling']==630 and value['credit_usage']['held']==0
    with db.transaction()as conn:
        row=row_for(conn,value['id']);cfg=row['config'];pair=cfg['production']
        assert row['config_sha256']==db.digest(cfg)
        assert pair['prompt']==body['prompt'] and pair['parameters']['duration_seconds']==duration
        assert pair['prompt_digest']==hashlib.sha256(body['prompt'].encode()).hexdigest()
        assert pair['approved_pair_id']!=f['source']['id']
        assert pair['pair_digest']!=f['source']['pair_digest']
        assert pair['runtime']['physical_device']==0 and pair['runtime']['gpu_uuid']==UUID
        assert pair['command_digests']==preview.command_digests(body['prompt'],pair['parameters'],pair['adapter_sha256'])
        assert set(pair['command_digests'])=={'baseline','candidate'}
        assert pair['settings']['output_frames']==24*duration and pair['settings']['native_frames']==24*duration+1
        assert pair['settings_digest']==db.digest(pair['settings'])
        assert pair['preview_scope']['request_id']==body['request_id']
        assert pair['preview_scope']['source_pair_digest']==f['source']['pair_digest']
        assert cfg['agents']['scope']==production.PRIVATE_PREVIEW_AGENT_SCOPE=='private-preview-v1'
        assert cfg['agent_capability_id']=='text-qwen35-9b'
        assert cfg[preview.DECISION_FIELD]==f['decision_state']['profiles']
        assert cfg['policy']['max_wall_seconds']==18000 and cfg['policy']['agent_call_limit']==9
        assert cfg['policy']['devices']==[0]
        assert pair['quality_qualified']is pair['release_qualified']is False
        assert preview.binding(conn,row,pair)['experiment_id']==row['id']
        proof=conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(row['id'],)).fetchone()
        assert proof['pair_identity_sha256']==db.digest(pair)
        assert proof['request_body_digest']==db.digest(body)
        assert proof['profile_sha256']==checksum(f)
        registered=conn.execute('SELECT * FROM model_lab_production_pairs WHERE approved_pair_id=%s',(pair['approved_pair_id'],)).fetchone()
        assert registered['identity_sha256']==proof['pair_identity_sha256']
        assert conn.execute('SELECT count(*)AS n FROM model_lab_tasks WHERE experiment_id=%s',(row['id'],)).fetchone()['n']==7
        assert conn.execute('SELECT count(*)AS n FROM model_lab_private_video_previews').fetchone()['n']==1
        prior=conn.execute('SELECT * FROM model_lab_production_pairs WHERE approved_pair_id<>%s ORDER BY approved_pair_id',(pair['approved_pair_id'],)).fetchall()
        assert prior==f['source_rows']
        assert production.authority_readonly(conn,row)is True
        no_child_effects(conn)


def test_original_068_and_pair_identity_cannot_be_rewritten_or_deleted(preview_fixture):
    response=create_preview(preview_fixture);assert response.status_code==201,response.text
    ident=response.json()['id']
    with db.transaction()as conn:
        row=row_for(conn,ident);pair_id=row['config']['production']['approved_pair_id']
        before=conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(ident,)).fetchone()
    statements=[
        ("UPDATE model_lab_private_video_previews SET profile_id='replacement'WHERE experiment_id=%s",ident),
        ('DELETE FROM model_lab_private_video_previews WHERE experiment_id=%s',ident),
        ("UPDATE model_lab_production_pairs SET identity_sha256=repeat('0',64)WHERE approved_pair_id=%s",pair_id),
        ('DELETE FROM model_lab_production_pairs WHERE approved_pair_id=%s',pair_id),
        ("UPDATE model_lab_experiments SET config=jsonb_set(config,'{production,prompt}','\"rewritten\"'::jsonb)WHERE id=%s",ident),
    ]
    for statement,param in statements:
        with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(statement,(param,))
    with db.transaction()as conn:
        assert conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(ident,)).fetchone()==before
        no_child_effects(conn)


def test_timeline_preview_rejects_duration_conflict_and_freezes_the_same_plan_on_admission(preview_fixture):
    from services.model_lab.production_orchestrator import preflight, preview_packet_budget
    f=preview_fixture;client=f['env']['client'];headers=f['env']['headers']('operator')
    prompt=('A continuous 30-second cinematic documentary tracking shot.\n'
            '- [0:00–0:08] The rover waits beside the arch.\n'
            '2. [0:08–0:17] It drives under that arch.\n'
            '[0:17–0:30] Hold on the parked rover beyond the arch.')
    endpoint='/v1/model-lab/private-video-preview/timeline'
    response=client.post(endpoint,headers=headers,json={'prompt':prompt,'duration_seconds':25})
    assert response.status_code==422
    assert response.json()['detail']['details']['timeline_error']=='TIMELINE_DURATION_MISMATCH'
    wrong=create_preview(f,duration=25,prompt=prompt)
    assert wrong.status_code==422
    assert f['scan_calls']==[]
    response=client.post(endpoint,headers=headers,json={'prompt':prompt,'duration_seconds':30})
    assert response.status_code==200,response.text
    proposed=response.json()
    assert proposed['timed'] is True and len(proposed['timeline']['beats'])==3
    with db.transaction() as conn:
        unstarted(conn)
    accepted=create_preview(f,duration=30,prompt=prompt)
    assert accepted.status_code==201,accepted.text
    with db.transaction() as conn:
        row=row_for(conn,accepted.json()['id']);config=row['config'];pair=config['production']
        assert pair['settings']['timeline']==proposed['timeline']
        assert pair['preview_scope']['timeline_sha256']==proposed['timeline_sha256']
        assert production.authority_readonly(conn,row) is True
        packet={'experiment_id':row['id'],'config':config,'config_sha256':row['config_sha256'],
                'preflight':preflight(config),'training_executed':False,'sealed_test_accessed':False,
                'primary_metric_qualified':False}
        assert len(preview_packet_budget(packet)['views'])==9
        no_child_effects(conn)


@pytest.mark.parametrize('preview_fixture',[{'device':4,'credits':630}],indirect=True)
def test_explicit_gpu4_timed_http_admission_persists_original_uuid_scope_and_selected_policy(preview_fixture):
    """Real disposable PostgreSQL/HTTP producer, synthetic external native seams.

    This creates no child, native action, generation, GPU reservation or quality
    evidence. The ordinary GPU0 fixture/default tests above remain unchanged.
    """
    from services.model_lab.production_orchestrator import preflight
    from . import model_lab_production_jobs as media
    f=preview_fixture;env=f['env'];key='explicit-gpu4-timed-original'
    prompt=('A continuous 30-second original rover tracking shot.\n'
            '- [0:00–0:08] The red rover waits at the arch.\n'
            '2. [0:08–0:17] It crosses under the arch.\n'
            '[0:17–0:30] Hold on the parked rover beyond the arch.')
    plan_response=env['client'].post('/v1/model-lab/private-video-preview/timeline',
        headers=env['headers']('operator'),json={'prompt':prompt,'duration_seconds':30})
    assert plan_response.status_code==200,plan_response.text
    proposal=plan_response.json()
    body=request_body(f,key,duration=30,prompt=prompt)
    response=create_preview(f,key=key,duration=30,body=body)
    assert response.status_code==201,response.text
    result=response.json();assert result['status']=='queued'and result['production_jobs']['jobs']=={}
    assert result['credit_usage']['ceiling']==630 and result['credit_usage']['held']==0
    with db.transaction()as conn:
        row=row_for(conn,result['id']);cfg=row['config'];pair=cfg['production']
        assert row['config_sha256']==db.digest(cfg)
        assert cfg['policy']['devices']==[4]and cfg['policy']['agent_call_limit']==9
        assert cfg['runtime']==pair['runtime']
        assert pair['runtime']['physical_device']==4 and pair['runtime']['gpu_uuid']==GPU4_UUID
        assert pair['preview_scope']['schema_version']=='ltx-private-video-preview-scope-v2'
        assert pair['preview_scope']['timeline_sha256']==proposal['timeline_sha256']
        assert pair['settings']['timeline']==proposal['timeline']
        assert pair['command_digests']==preview.command_digests(prompt,pair['parameters'],pair['adapter_sha256'],timeline_plan=proposal['timeline'])
        assert pair['settings_digest']==db.digest(pair['settings'])
        assert cfg['agents']['scope']==production.PRIVATE_PREVIEW_AGENT_SCOPE
        assert cfg['agent_capability_id']=='text-qwen35-9b'
        assert all(preflight(cfg)['executed_checks'].values())
        assert all(media._cap(row,pair,variant)['resource_pool_id']=='gpu-media'for variant in ['baseline','candidate'])
        assert media._device_metadata(pair)['physical_uuid']==GPU4_UUID
        assert preview.binding(conn,row,pair)['experiment_id']==row['id']
        assert production.authority_readonly(conn,row)is True
        proof=conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(row['id'],)).fetchone()
        assert proof['pair_identity_sha256']==db.digest(pair)and proof['request_body_digest']==db.digest(body)
        prior=conn.execute('SELECT * FROM model_lab_production_pairs WHERE approved_pair_id<>%s ORDER BY approved_pair_id',(pair['approved_pair_id'],)).fetchall()
        assert prior==f['source_rows']
        assert conn.execute('SELECT count(*)AS n FROM model_lab_tasks WHERE experiment_id=%s',(row['id'],)).fetchone()['n']==7
        no_child_effects(conn)
    replay=create_preview(f,key=key,duration=30,body=body)
    assert replay.status_code==201 and replay.json()['id']==result['id']


def test_exact_replay_is_original_even_after_profile_disabled(preview_fixture):
    f=preview_fixture;body=request_body(f)
    first=create_preview(f,body=body);assert first.status_code==201,first.text
    f['document']['enabled']=False;private(f['path'],f['document'])
    replay=create_preview(f,body=body)
    assert replay.status_code==201 and replay.json()['id']==first.json()['id']
    changed=create_preview(f,body={**body,'prompt':'Different original scene.'})
    assert changed.status_code==409
    fresh=create_preview(f,key='after-disabled')
    assert fresh.status_code==503
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)AS n FROM model_lab_experiments').fetchone()['n']==1
        assert conn.execute('SELECT count(*)AS n FROM model_lab_private_video_previews').fetchone()['n']==1
        no_child_effects(conn)


def test_concurrent_identical_preview_posts_share_one_original_068_and_pair(preview_fixture):
    with ThreadPoolExecutor(max_workers=4)as pool:
        responses=list(pool.map(lambda _:create_preview(preview_fixture),range(4)))
    assert all(r.status_code==201 for r in responses),[(r.status_code,r.text)for r in responses]
    assert len({r.json()['id']for r in responses})==1
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)AS n FROM model_lab_experiments').fetchone()['n']==1
        assert conn.execute('SELECT count(*)AS n FROM model_lab_private_video_previews').fetchone()['n']==1
        assert conn.execute('SELECT count(*)AS n FROM model_lab_production_pairs').fetchone()['n']==len(preview_fixture['source_rows'])+1
        no_child_effects(conn)


@pytest.mark.parametrize('condition',['profile_sha','head_epoch','profile_workspace','nonstaff','viewer','stepup'])
def test_stale_profile_head_scope_or_auth_fails_before_any_child_or_parent(preview_fixture,condition):
    f=preview_fixture;body=request_body(f);user='operator';expected=409
    if condition=='profile_sha':body['expected_profile_sha256']='0'*64
    if condition=='head_epoch':body['expected_head_epoch']=2
    if condition=='profile_workspace':
        f['document']['profiles'][0]['workspace_id']='workspaceB'
        private(f['path'],f['document']);body['expected_profile_sha256']=checksum(f);expected=404
    if condition=='nonstaff':user='owner';expected=403
    if condition in {'viewer','stepup'}:
        with db.transaction()as conn:
            if condition=='viewer':conn.execute("UPDATE memberships SET role='viewer'WHERE user_id='operator'AND workspace_id='workspaceA'")
            else:conn.execute("UPDATE session_stepups SET expires_at=now()WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='operator')")
        expected=403
    response=create_preview(f,user=user,body=body)
    assert response.status_code==expected,response.text
    with db.transaction()as conn:
        unstarted(conn)
        assert conn.execute('SELECT * FROM model_lab_production_pairs ORDER BY approved_pair_id').fetchall()==f['source_rows']


@pytest.mark.parametrize('preview_fixture',[629],indirect=True)
def test_one_credit_short_of_real_630_quote_is_rejected_before_agent_or_native(preview_fixture):
    assert preview_fixture['credits']==629
    response=create_preview(preview_fixture)
    assert response.status_code==402,response.text
    assert response.json()['detail']['code']=='insufficient_credits'
    with db.transaction()as conn:unstarted(conn)
    assert preview_fixture['scan_calls']==[]


@pytest.mark.parametrize('status',['review','block'])
def test_current_input_safety_denial_precedes_parent_jobs_and_holds(preview_fixture,status):
    f=preview_fixture;calls=[]
    def synthetic_deny(*args,**kwargs):
        calls.append((args,kwargs))
        return safety.Decision(status,'manual_review'if status=='review'else'safety_block',
                               'policy-v1','scanner-v1',True)
    f['env']['monkeypatch'].setattr(safety,'scan',synthetic_deny)
    response=create_preview(f)
    assert response.status_code==422,response.text
    assert len(calls)==1 and calls[0][1]['phase']=='input'
    assert calls[0][1]['text']==request_body(f)['prompt']
    with db.transaction()as conn:
        unstarted(conn)
        assert conn.execute('SELECT * FROM model_lab_production_pairs ORDER BY approved_pair_id').fetchall()==f['source_rows']
        assert billing.credits(conn,'workspaceA','creator')['available_credits']==630


def test_short_real_session_disables_schema_and_rejects_before_safety_or_parent(preview_fixture):
    f=preview_fixture;env=f['env']
    with db.transaction()as conn:
        conn.execute("UPDATE sessions SET expires_at=now()+interval '17999 seconds'WHERE user_id='operator'")
    schema=env['client'].get(SCHEMA_URL,headers=env['headers']('operator'))
    assert schema.status_code==200,schema.text
    assert schema.json()['profiles'] and schema.json()['authorization']['can_create']is False
    assert 'session'in schema.json()['authorization']['reason'].lower()
    response=create_preview(f)
    assert response.status_code==403,response.text
    assert response.json()['detail']['code']=='model_lab_private_preview_session_short'
    assert f['scan_calls']==[]
    with db.transaction()as conn:unstarted(conn)


@pytest.mark.parametrize('extra',[{'path':'/unapproved/adapter'},{'variant':'candidate'},
    {'runtime':{'physical_device':4}},{'preview_scope':True},{'agent_scope':'campaign-v1'},
    {'max_execution_seconds':999999},{'release_qualified':True}])
def test_browser_cannot_supply_paths_runtime_variant_authority_or_budgets(preview_fixture,extra):
    response=create_preview(preview_fixture,**extra)
    assert response.status_code==422,response.text
    with db.transaction()as conn:unstarted(conn)


def test_five_hour_delegation_requires_original_068_and_typed_preview_parent(preview_fixture):
    response=create_preview(preview_fixture);assert response.status_code==201,response.text
    with db.transaction()as conn:
        row=row_for(conn,response.json()['id'])
        original=datetime.fromisoformat(row['config']['authorization']['admitted_stepup_expires_at'])
        assert preview.child_delegation(conn,row,original)is True
        assert lab.execution_delegation_valid(conn,row,original,max_seconds=7200)is True
        assert lab.delegation_valid(row['config']['authorization'],original,max_seconds=7200)is False
        assert lab.delegation_valid(row['config']['authorization'],original,max_seconds=18000)is False
        assert preview.child_delegation(conn,row,original+timedelta(seconds=1))is False
        mutations=[]
        changed=deepcopy(row);changed['id']='unrecorded-parent';mutations.append(changed)
        changed=deepcopy(row);changed['operation']='train_evaluate';mutations.append(changed)
        changed=deepcopy(row);changed['config']['operation']='train_evaluate';mutations.append(changed)
        changed=deepcopy(row);changed['config'].pop('private_video_preview');mutations.append(changed)
        changed=deepcopy(row);changed['config']['private_video_preview']['request_id']='copied-request';mutations.append(changed)
        changed=deepcopy(row);changed['config']['production']['preview_scope']['request_id']='copied-request';mutations.append(changed)
        changed=deepcopy(row);changed['config']['production']['preview_scope']['source_pair_digest']='0'*64;mutations.append(changed)
        changed=deepcopy(row);changed['config']['authorization']['execution_expires_at']=(datetime.fromisoformat(changed['config']['authorization']['admitted_at'])+timedelta(seconds=18001)).isoformat();mutations.append(changed)
        for changed in mutations:
            assert preview.child_delegation(conn,changed,original)is False
        no_child_effects(conn)


def test_profile_revocation_stops_new_authority_preserving_original_metadata(preview_fixture):
    f=preview_fixture;response=create_preview(f);assert response.status_code==201,response.text
    ident=response.json()['id']
    with db.transaction()as conn:
        row=row_for(conn,ident)
        proof=conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(ident,)).fetchone()
        assert production.authority_readonly(conn,row)is True
    f['document']['enabled']=False;private(f['path'],f['document'])
    with db.transaction()as conn:
        assert production.authority_readonly(conn,row)is False
        assert row_for(conn,ident)['config']==row['config']
        assert conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(ident,)).fetchone()==proof
        no_child_effects(conn)


def test_unqualified_closing_stage_denies_schema_and_admission_before_any_spend(preview_fixture):
    f=preview_fixture;f['decision_state']['available']=False
    schema=f['env']['client'].get(SCHEMA_URL,headers=f['env']['headers']('operator'))
    assert schema.status_code==200 and schema.json()['profiles']
    assert schema.json()['authorization']['can_create']is False
    assert 'decision formats'in schema.json()['authorization']['reason']
    response=create_preview(f)
    assert response.status_code==503 and response.json()['detail']['code']=='model_lab_private_preview_unavailable'
    assert f['scan_calls']==[]
    with db.transaction()as conn:unstarted(conn)


@pytest.mark.parametrize('change',['withdrawn','new_evidence'])
def test_decision_profile_revocation_stops_future_native_authority_without_rewriting_recovery(preview_fixture,change):
    f=preview_fixture;first=create_preview(f);assert first.status_code==201,first.text
    ident=first.json()['id']
    with db.transaction()as conn:
        original=row_for(conn,ident);assert production.authority_readonly(conn,original)is True
    if change=='withdrawn':f['decision_state']['available']=False
    else:f['decision_state']['profiles']['stages']['complete']['output_profile_sha256']='0'*64
    with db.transaction()as conn:
        assert production.authority_readonly(conn,original)is False
        assert row_for(conn,ident)==original
        no_child_effects(conn)
    replay=create_preview(f);assert replay.status_code==201 and replay.json()['id']==ident
    recovered=f['env']['client'].get('/v1/model-lab/experiments/by-request/custom-preview-one',headers=f['env']['headers']('operator'))
    assert recovered.status_code==200 and recovered.json()['config']==first.json()['config']
    assert recovered.json()['status']==first.json()['status']
