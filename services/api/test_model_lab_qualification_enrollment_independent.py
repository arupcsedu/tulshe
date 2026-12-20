"""Independent finite/original067 software controls; no real enrollment grant.

Use synthetic profile/SQL seams only. These assertions do not establish native
execution, human qualification, science admission or actual available resources.
"""
from copy import deepcopy
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace

import pytest

from services.api import model_lab_qualification_enrollment as enroll
from services.api.db import now, digest


@pytest.fixture
def profile(monkeypatch):
    monkeypatch.setattr(enroll,'source_digest',lambda:'a'*64)
    return {'schema_version':enroll.SCHEMA+'-profile','action_id':'synthetic-original-qualification',
        'source_sha256':'a'*64,'expires_at':(now()+timedelta(days=3)).isoformat(),
        'scope':{'workspace_id':'synthetic-workspace','campaign_id':'synthetic-campaign','operator_id':'synthetic-operator',
            'head_epoch':1,**dict.fromkeys(['campaign_config_sha256','dataset_digest','serving_authority_sha256','serving_runtime_sha256'],'b'*64)},
        'preregistration':{'id':'synthetic-frozen-protocol','content_sha256':'c'*64},'source_pair_id':'synthetic-approved-existing-pair',
        'host_profile':{'path':'/tmp/synthetic-existing-host-profile','sha256':'d'*64},
        'prompts':[{'sample_id':'scn09600-cam00','seed':42,'prompt':'Original synthetic scene, explicit engineering software fixture.'}],
        'pair_budget':{'max_credits':630,'max_execution_seconds':300,'max_storage_bytes':8*1024**2,'retention_days':3},
        'limits':{'max_wall_seconds':1200,'max_credits':630,'max_storage_bytes':64*1024**2,'max_native_operations':2,'max_active_parents':1}}


@pytest.mark.parametrize('area,key,value',[
    ('limits','max_wall_seconds',True),('limits','max_wall_seconds',604801),('limits','max_wall_seconds',479),
    ('limits','max_credits',629),('limits','max_credits',True),('limits','max_active_parents',2),
    ('limits','max_native_operations',1),('limits','max_storage_bytes',1024**2),
    ('pair_budget','max_execution_seconds',299),('pair_budget','max_credits',631),
    ('pair_budget','retention_days',False),('pair_budget','max_storage_bytes',2**40),
    ('scope','head_epoch',True),('scope','dataset_digest','not-a-pin'),
    (None,'source_sha256','0'*64),(None,'expires_at',(now()-timedelta(hours=1)).isoformat()),
    (None,'callback','arbitrary_handler'),(None,'funded',True),(None,'qualified_metric_issued',True),
    (None,'max_active_parents',2)])
def test_original_whole_enrollment_caps_never_accept_booleans_or_hidden_authority(profile,area,key,value):
    (profile[area]if area else profile)[key]=value
    with pytest.raises(ValueError):enroll.validate_profile(profile)


def test_whole_enrollment_budget_counts_each_native_pair_and_nine_agents_before_effects(profile):
    assert enroll.validate_profile(profile)==profile
    p=deepcopy(profile);p['prompts'].append({**p['prompts'][0],'sample_id':'scn09601-cam00'})
    with pytest.raises(ValueError):enroll.validate_profile(p)
    p['limits'].update(max_credits=1260,max_native_operations=4,max_storage_bytes=128*1024**2)
    assert enroll.validate_profile(p)==p


@pytest.mark.parametrize('damage',['test_split','repeat','unsorted','seed','prompt','reference'])
def test_enrollment_only_frozen_validation_prompts_and_supported_controls(profile,damage):
    p=deepcopy(profile)
    if damage=='test_split':p['prompts'][0]['sample_id']='scn09900-cam00'
    elif damage=='repeat':p['prompts'].append(deepcopy(p['prompts'][0]))
    elif damage=='unsorted':p['prompts']=[{**p['prompts'][0],'sample_id':'scn09601-cam00'},p['prompts'][0]]
    elif damage=='seed':p['prompts'][0]['seed']=True
    elif damage=='prompt':p['prompts'][0]['prompt']='malformed\0prompt'
    elif damage=='reference':p['prompts'][0]['reference_asset_id']='unapproved-reference'
    with pytest.raises(ValueError):enroll.validate_profile(p)


def test_historical_profile_is_readable_but_can_never_start_new_work_after_expiry(profile):
    profile['expires_at']='2000-01-01T00:00:00Z'
    with pytest.raises(ValueError):enroll.validate_profile(profile)
    assert enroll.validate_profile(profile,active=False)==profile


@pytest.mark.parametrize('revoked',[False,True])
def test_claim_consumes_only_original_queued_and_negative_claim_is_terminal(monkeypatch,revoked):
    row={'id':'synthetic-original','status':'queued','worker_id':None,'lease_token':None,'config':{
        'inputs':{'slots':[{'sample_id':'synthetic-slot'}]},'pair_budget':{'max_execution_seconds':300},
        'execution_expires_at':(now()+timedelta(hours=1)).isoformat()}}
    queries=[];terminal=[]
    class SQL:
        def execute(self,q,args=()):
            queries.append(q)
            if q.startswith('SELECT'):return SimpleNamespace(fetchone=lambda:deepcopy(row))
            return SimpleNamespace(fetchone=lambda:{**deepcopy(row),'status':'running','worker_id':args[0],'lease_token':args[1]})
    @contextmanager
    def tx():yield SQL()
    monkeypatch.setattr(enroll,'transaction',tx)
    def current(*a,**k):
        if revoked:raise ValueError('BOOTSTRAP_QUALIFICATION_SYNTHETIC_REVOKED')
    monkeypatch.setattr(enroll,'current',current)
    monkeypatch.setattr(enroll,'_terminal',lambda conn,original,status,receipt:terminal.append((original['id'],status,receipt)))
    actual=enroll.claim('synthetic-worker','synthetic-original')
    assert "status='queued'"in queries[0]and 'SKIP LOCKED'in queries[0]
    assert(actual is None)==revoked
    if revoked:
        assert terminal[0][0:2]==('synthetic-original','incomplete')and terminal[0][2]['native_started']is False
    else:assert actual['status']=='running'and terminal==[]


def test_delegation_is_exact_existing_service_grant_not_a_new_stepup(monkeypatch):
    start=now()-timedelta(hours=1);end=now()+timedelta(hours=1);stepup=start+timedelta(minutes=5)
    row={'id':'synthetic-original','profile_sha256':'a'*64,'config_sha256':'b'*64,'session_hash':'original-session',
        'config':{'admitted_at':start.isoformat(),'execution_expires_at':end.isoformat(),'pair_budget':{'max_execution_seconds':7200}}}
    parent={'operation':'production_evaluation','session_hash':'original-session','config':{'operation':'production_evaluation','engineering_qualification':{
        'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']},
        'authorization':{'admitted_at':(now()-timedelta(minutes=1)).isoformat(),'admitted_stepup_expires_at':stepup.isoformat(),
            'execution_expires_at':end.isoformat()}}}
    class SQL:
        def execute(self,*a):return SimpleNamespace(fetchone=lambda:deepcopy(row))
    monkeypatch.setattr(enroll,'current',lambda *a,**k:row)
    monkeypatch.setattr(enroll,'_load',lambda *a,**k:({}, {'stepup_expires_at':stepup.isoformat()}))
    # Time/provenance seam only: real enrolled-phase authority has independent
    # factory/enrollment controls and must still be called by this wrapper.
    checked=[]
    monkeypatch.setattr(enroll,'authority',lambda *a,**k:checked.append(k.get('lock'))or True)
    assert enroll.child_delegation(SQL(),parent,stepup)
    assert checked==[False]
    assert not enroll.child_delegation(SQL(),parent,stepup+timedelta(seconds=1))
    parent['config']['authorization']['execution_expires_at']=(end+timedelta(seconds=1)).isoformat()
    assert not enroll.child_delegation(SQL(),parent,stepup)
    parent['config']['authorization']['execution_expires_at']=end.isoformat()
    parent['operation']='train_evaluate'
    assert not enroll.child_delegation(SQL(),parent,stepup)
    parent['operation']='production_evaluation'
    def foreign(*a,**k):raise ValueError('BOOTSTRAP_QUALIFICATION_NOT_ENROLLED')
    monkeypatch.setattr(enroll,'authority',foreign)
    assert not enroll.child_delegation(SQL(),parent,stepup)


def test_public_enrollment_status_never_exposes_adapters_sessions_or_positive_qualifications():
    row={'id':'original','campaign_id':'campaign','head_epoch':1,'preregistration_id':'frozen-protocol','request_id':'original-request',
        'config_sha256':'a'*64,'status':'running','cancel_requested':False,'session_hash':'private-original-session',
        'config':{'inputs':{'slots':[{}],'source_pair':{'private':'not a public model claim'}}}}
    result=enroll.public(row)
    assert result['planned_pairs']==1 and result['max_active_parents']==1
    for key in ['qualified_metric_issued','scientific_training_admitted','quality_qualified','release_qualified']:assert result[key]is False
    assert not {'config','session_hash','source_pair','lease_token'}&set(result)


@pytest.mark.parametrize('damage',[None,'active','duplicate','storage','wrong_slot'])
def test_slot_reservation_is_exact_one_active_parent_and_once_only_before_commands(monkeypatch,damage):
    slot={'sample_id':'scn09600-cam00','seed':42,'prompt':'Synthetic frozen prompt','prompt_sha256':'c'*64,
        'settings_sha256':'d'*64,'case_ids':['baseline-slot','candidate-slot']}
    amount=4*8*1024**2+2*1024**2
    row={'id':'original','config_sha256':'a'*64,'reserved_storage':amount if damage=='storage'else 0,
        'config':{'inputs':{'slots':[slot]},'pair_budget':{'max_storage_bytes':8*1024**2},'limits':{'max_storage_bytes':amount}}}
    calls=[]
    class SQL:
        def execute(self,q,args=()):
            calls.append(q)
            if q.startswith('SELECT 1 FROM '+enroll.PAIRS):
                active="status IN('started','queued')"in q
                return SimpleNamespace(fetchone=lambda:{'original':True}if damage==('active'if active else'duplicate')else None)
            if q.startswith('INSERT INTO '+enroll.PAIRS):
                return SimpleNamespace(fetchone=lambda:{'id':args[0],'collection_id':args[1],'slot':args[2],
                    'intent':args[3].obj,'intent_sha256':args[4]})
            if q.startswith('UPDATE '+enroll.TABLE):return SimpleNamespace(fetchone=lambda:None)
            pytest.fail(q)
    @contextmanager
    def tx():yield SQL()
    monkeypatch.setattr(enroll,'transaction',tx)
    def current(conn,subject,**kwargs):assert kwargs.get('lock')is True;return deepcopy(row)
    monkeypatch.setattr(enroll,'current',current)
    selected={**slot,'prompt':'unapproved'}if damage=='wrong_slot'else deepcopy(slot)
    if damage:
        with pytest.raises(ValueError):enroll.start_pair(row,selected)
        assert not any(q.startswith('INSERT')for q in calls)
    else:
        result=enroll.start_pair(row,selected)
        assert result['intent']['slot']==slot and result['intent']['reserved_storage_bytes']==amount
        assert result['intent_sha256']==digest(result['intent'])
        assert len([q for q in calls if q.startswith('INSERT')])==1


def test_catalog_does_not_load_host_adapter_or_native_profiles(profile,monkeypatch):
    monkeypatch.setattr(enroll,'catalog',lambda:{'profiles':[{'id':'opaque-approved','path':'synthetic-private','sha256':'c'*64}]})
    monkeypatch.setattr(enroll.shared,'private_profile',lambda *a,**k:deepcopy(profile))
    monkeypatch.setattr(enroll.shared,'current_operator',lambda *a,**k:None)
    monkeypatch.setattr(enroll,'_inputs',lambda *a,**k:pytest.fail('GET opened actual adapter/native input preflight'))
    value=enroll.catalog_status(None,profile['scope']['workspace_id'],profile['scope']['operator_id'])
    assert value['profiles'][0]['id']=='opaque-approved'and value['profiles'][0]['profile_is_not_admission']is True
    assert value['qualified_metric_issued']is False and 'path'not in value['profiles'][0]
    assert enroll.catalog_status(None,'foreign-workspace',profile['scope']['operator_id'])['profiles']==[]


@pytest.mark.parametrize('binding_rejected',[False,True])
@pytest.mark.parametrize('baseline_only',[False,True])
def test_actual_parent_factory_enrolls_both_slots_atomically_before_any_model_jobs(profile,monkeypatch,binding_rejected,baseline_only):
    """Real factory/config constructor, inert native-byte and protocol seams.

    The SQL store simulates commit/rollback; owned SQL tests remain separate.
    Nothing here inserts a real parent or pretends to be native qualification.
    """
    if baseline_only:
        from .test_model_lab_baseline_enrollment import baseline
        profile=baseline(profile)
    variants=enroll.native_variants(profile)
    from services.api import model_lab_grounded_qualification as q,model_lab_production as serving
    from services.model_lab import production,campaign_native
    from services.workers.media.native import private_ltx_client
    from services.model_lab.test_production_orchestrator import row as ordinary_parent
    source=ordinary_parent()['config']['production'];source.update(runtime={'physical_device':0,'gpu_uuid':'synthetic-gpu-uuid'})
    sample=profile['prompts'][0];settings={'synthetic_frozen_native_settings':True}
    slot={**sample,'prompt_sha256':__import__('hashlib').sha256(sample['prompt'].encode()).hexdigest(),
        'settings_sha256':digest(settings),'case_ids':['frozen-'+v+'-case'for v in variants]}
    roles=enroll.lab.role_manifest(required=True,scope=enroll.SCOPE)
    row={'id':'original','workspace_id':profile['scope']['workspace_id'],'campaign_id':profile['scope']['campaign_id'],
        'operator_id':profile['scope']['operator_id'],'owner_id':'synthetic-owner','session_hash':'synthetic-session','head_epoch':1,
        'preregistration_id':profile['preregistration']['id'],'profile_sha256':'a'*64,'config_sha256':'b'*64,
        'config':{'inputs':{'source_pair':source,'runtime':source['runtime'],'agent_manifest':roles,
            'validation_manifest_digest':'c'*64,'grid_sha256':digest([slot]),'slots':[slot]},
            'execution_expires_at':(now()+timedelta(hours=1)).isoformat()}}
    intent={'schema_version':enroll.SCHEMA+'-pair-intent','collection_id':row['id'],'config_sha256':row['config_sha256'],
        'slot':slot,'reserved_storage_bytes':4*profile['pair_budget']['max_storage_bytes']+2*1024**2}
    phase={'id':'original-pair','collection_id':row['id'],'slot':'scn09600-cam00:42','status':'started','experiment_id':None,
        'intent':intent,'intent_sha256':digest(intent)}
    state={'tx':False,'parents':{},'phase':deepcopy(phase),'tasks':[],'events':[]}
    class SQL:
        def execute(self,query,args=()):
            if query=='SET TRANSACTION READ ONLY':return SimpleNamespace()
            if query.startswith('SELECT * FROM '+enroll.PAIRS):return SimpleNamespace(fetchone=lambda:deepcopy(state['phase']))
            if query.startswith('SELECT * FROM workspaces'):return SimpleNamespace(fetchone=lambda:{'id':row['workspace_id']})
            if query.startswith('INSERT INTO projects'):return SimpleNamespace()
            if query.startswith('INSERT INTO model_lab_experiments'):
                cfg=args[8].obj;parent={'id':args[0],'config':deepcopy(cfg),'config_sha256':args[9]}
                state['parents'][parent['id']]=parent;state['events'].append('insert-original-parent')
                return SimpleNamespace(fetchone=lambda:deepcopy(parent))
            if query.startswith('INSERT INTO model_lab_production_evaluations'):
                state['events'].append('bind-accounting');return SimpleNamespace()
            if query.startswith('INSERT INTO model_lab_tasks'):
                state['tasks'].append(args[1]);return SimpleNamespace()
            if query.startswith('UPDATE '+enroll.PAIRS):
                assert state['events'][-1]=='enroll-both-frozen-slots'
                state['phase'].update(status='queued',experiment_id=args[0],pair_sha256=args[1]);return SimpleNamespace()
            pytest.fail('Factory attempted unexpected SQL: '+query)
    @contextmanager
    def tx():
        before=deepcopy({k:v for k,v in state.items()if k!='tx'});state['tx']=True
        try:yield SQL()
        except BaseException:
            state.update(before);raise
        finally:state['tx']=False
    def build(*args,**kwargs):
        assert not state['tx'];state['events'].append('native-command-constructor-outside-locks')
        return {'settings_digest':digest(settings),'settings':settings,'digest':'d'*64,'command_digests':{v:('e'if v=='baseline'else'f')*64 for v in variants}}
    def bind(conn,campaign,preregistration_id,bindings):
        assert state['tx']and len(state['parents'])==1 and len(state['tasks'])==7
        parent=next(iter(state['parents'].values()))
        assert sorted(b['case_id']for b in bindings)==slot['case_ids']
        assert all(b['experiment_id']==parent['id']and b['experiment_config_sha256']==parent['config_sha256']for b in bindings)
        assert preregistration_id==row['preregistration_id']
        pair=parent['config']['production']
        assert set(pair['command_digests'])==set(variants)
        assert pair['campaign_scope']['control_kind']==('base-only'if baseline_only else'adapter-pair')
        assert pair.get('baseline_authorization_handle_only',False)is baseline_only
        assert parent['config']['production']['adapter_sha256']==source['adapter_sha256']
        assert parent['config']['policy']['production_eligible']is False
        assert parent['config']['agents']['scope']==enroll.SCOPE
        if binding_rejected:raise ValueError('SYNTHETIC_STAGED_BINDING_REJECTED')
        state['events'].append('enroll-both-frozen-slots')
    monkeypatch.setattr(enroll,'transaction',tx);monkeypatch.setattr(enroll,'current',lambda *a,**k:row)
    monkeypatch.setattr(enroll,'_load',lambda *a,**k:(profile,{'stepup_expires_at':(now()+timedelta(minutes=4)).isoformat()}))
    monkeypatch.setattr(campaign_native,'load_profile',lambda *a:{'raw_sha256':profile['host_profile']['sha256'],'value':{'weights':'synthetic-unused-weights'}})
    monkeypatch.setattr(private_ltx_client,'_configuration',lambda:(None,{'story_profile':{}},None))
    monkeypatch.setattr(serving,'_document',lambda:({'adapter_store':'synthetic-unused-store'},'a'*64,'b'*64))
    monkeypatch.setattr(production,'_scope',lambda *a,**k:'synthetic-unused-output')
    monkeypatch.setattr(production,'build_pair',build);monkeypatch.setattr(serving,'_check_affordability',lambda *a:None)
    monkeypatch.setattr(enroll.shared,'current_operator',lambda *a,**k:{'id':row['campaign_id']})
    monkeypatch.setattr(q,'bind_parents',bind)
    def guard():assert not state['tx'];return True
    if binding_rejected:
        with pytest.raises(ValueError,match='STAGED_BINDING_REJECTED'):enroll.create_parent(row,phase,guard)
        assert state['parents']=={}and state['tasks']==[]and state['phase']['status']=='started'
    else:
        parent=enroll.create_parent(row,phase,guard)
        assert state['phase']['status']=='queued'and state['phase']['experiment_id']==parent['id']
        assert state['phase']['pair_sha256']==digest(parent['config']['production'])
        assert state['events'][0]=='native-command-constructor-outside-locks'


@pytest.mark.parametrize('failure',['source','revoked'])
def test_consumed_original_failure_before_heartbeat_still_receives_terminal_custody(monkeypatch,failure):
    from services.model_lab import qualification_enrollment as execution
    events=[]
    row={'id':'original','status':'running','worker_id':'original-worker','lease_token':'original-lease','config':{'inputs':{'slots':[{}]}}}
    def source():
        if failure=='source':raise ValueError('SYNTHETIC_SOURCE_CHANGED')
        return 'a'*64
    def current(*a,**k):raise ValueError('SYNTHETIC_AUTHORITY_REVOKED')
    @contextmanager
    def tx():yield None
    monkeypatch.setattr(execution,'transaction',tx)
    monkeypatch.setattr(enroll,'source_digest',source);monkeypatch.setattr(enroll,'current',current)
    monkeypatch.setattr(enroll,'incomplete',lambda original,reason:events.append((original['id'],reason)))
    monkeypatch.setattr(execution.threading,'Thread',lambda *a,**k:pytest.fail('Revoked original started heartbeat'))
    monkeypatch.setattr(enroll,'start_pair',lambda *a:pytest.fail('Revoked original started a pair'))
    with pytest.raises(ValueError):execution.execute(row)
    assert events==[('original','ORIGINAL_INTERRUPTED_ValueError')]


@pytest.mark.parametrize('mode',['pending_ack','replacement_claim','model_veto'])
def test_completed_parent_waits_only_original_cleanup_and_preserves_veto(monkeypatch,mode):
    from services.api import model_lab_production as serving,model_lab_production_jobs as media
    parent={'id':'parent','config_sha256':'a'*64,'status':'blocked'if mode=='model_veto'else'completed',
        'config':{'production':{}}}
    agent_ids=['agent-'+str(i)for i in range(9)];video_ids=['baseline','candidate'];stamp=now()
    state={'ack':False,'waits':0}
    class SQL:
        def execute(self,q,args=()):
            if q.startswith('SELECT * FROM model_lab_experiments'):return SimpleNamespace(fetchone=lambda:deepcopy(parent))
            if q.startswith('SELECT id FROM jobs'):return SimpleNamespace(fetchall=lambda:[{'id':v}for v in video_ids])
            if q.startswith('SELECT * FROM jobs'):return SimpleNamespace(fetchone=lambda:{'id':args[0],'state':'completed','cancel_requested':False,
                'charge_state':'settled','charged_credits':225 if args[0]in video_ids else 20,'released_credits':0,
                'max_credits':225 if args[0]in video_ids else 20,'updated_at':stamp})
            if q.startswith('SELECT * FROM execution_leases'):return SimpleNamespace(fetchall=lambda:[{'claim_ordinal':2 if mode=='replacement_claim'else 1,
                'clock_anomaly':False,'closed_at':stamp,'close_reason':'completed'}])
            if q.startswith('SELECT * FROM outbox'):return SimpleNamespace(fetchone=lambda:{'done':True,'lease_token':None})
            if q.startswith('SELECT * FROM job_capacity'):return SimpleNamespace(fetchone=lambda:{'released_at':stamp})
            if q.startswith('SELECT * FROM runtime_purges'):return SimpleNamespace(fetchone=lambda:{'state':'done'if state['ack']else'pending',
                'last_error_class':None,'updated_at':stamp})
            pytest.fail(q)
    @contextmanager
    def tx():yield SQL()
    monkeypatch.setattr(enroll,'transaction',tx)
    monkeypatch.setattr(serving,'canonical_parent_receipt',lambda *a:{'all_agent_jobs_completed':True,'canonical_agent_job_ids':agent_ids})
    monkeypatch.setattr(media,'canonical_child_receipt',lambda conn,ident,ws:{'id':ident,'variant':ident,'native_worker_lease':'private'})
    def sleep(_):state['waits']+=1;state['ack']=True
    if mode!='pending_ack':
        with pytest.raises(ValueError):enroll.wait_parent({'workspace_id':'workspace','profile':{'schema_version':enroll.SCHEMA+'-profile'}},parent,lambda:True,sleep=sleep)
        assert state['waits']==0
    else:
        result=enroll.wait_parent({'workspace_id':'workspace','profile':{'schema_version':enroll.SCHEMA+'-profile'}},parent,lambda:True,sleep=sleep)
        assert state['waits']==1 and len(result['children'])==2
        assert all('native_worker_lease'not in child for child in result['children'])
        assert result['qualified_metric_issued']is False
