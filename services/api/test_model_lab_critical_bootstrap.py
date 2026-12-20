"""Pure synthetic engineering controls; no DB, provider, adapter, media or GPU.

Inert SQL below tests prospective call order and exact evidence rejection. It
does not stand in for root's owned PostgreSQL or native whole-case acceptance.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

import pytest

from . import model_lab_critical_bootstrap as critical, model_lab_scanner_bootstrap as approved, safety
from .db import digest, now


@pytest.fixture
def profile(monkeypatch):
    binding={'policy_version':'synthetic-policy','scanner_release':'synthetic-release','endpoint_sha256':'a'*64}
    monkeypatch.setattr(critical,'source_digest',lambda:'b'*64)
    monkeypatch.setattr(approved,'scanner_binding',lambda:deepcopy(binding))
    scope={k:'c'*64 if k.endswith(('_sha256','_digest'))else'synthetic-'+k for k in[
        'workspace_id','operator_id','campaign_id','campaign_config_sha256','dataset_digest',
        'budget_scope_digest','source_pair_id','candidate_digest']}
    scope['head_epoch']=1
    return {'schema_version':critical.SCHEMA+'-profile','action_id':'synthetic-original','scope':scope,
        'approval':{k:'d'*64 if k!='case_id'else'synthetic-case'for k in approved.APPROVAL_FIELDS},
        'session_hash':'e'*64,'source_sha256':'b'*64,'scanner_binding':binding,
        'boot_sha256':critical.process_identity()['boot_sha256'],'expires_at':(now()+timedelta(hours=2)).isoformat(),
        'budgets':{'max_wall_seconds':3600,'max_credits':405,'pair_storage_bytes':64*1024**2,
            'max_storage_bytes':512*1024**2,'retention_days':1}}


def save(tmp_path,profile):
    path=tmp_path/'synthetic-profile.json';raw=json.dumps(profile).encode();path.write_bytes(raw);path.chmod(0o600)
    return path,hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize('area,key,value',[
    ('budgets','max_wall_seconds',True),('budgets','max_wall_seconds',7201),('budgets','max_wall_seconds',299),
    ('budgets','max_credits',406),('budgets','max_credits',True),('budgets','max_storage_bytes',2**60),
    ('budgets','pair_storage_bytes',0),('budgets','max_storage_bytes',1),('budgets','retention_days',31),
    ('scope','head_epoch',True),('scope','candidate_digest','not-a-pin'),('approval','case_sha256','bad'),
    (None,'boot_sha256','0'*64),(None,'source_sha256','0'*64),(None,'session_hash','not-a-pin'),
    (None,'expires_at','2020-01-01T00:00:00Z'),(None,'expires_at','bad'),
    (None,'quality_qualified',True),(None,'devices',[0,4]),(None,'funded',True)])
def test_only_exact_original_private_finite_profile_is_admissible(profile,tmp_path,area,key,value):
    (profile[area]if area else profile)[key]=value
    path,pin=save(tmp_path,profile)
    with pytest.raises(ValueError):critical.load_profile(path,pin)


def test_external_pin_and_permissions_remain_required_even_for_status(profile,tmp_path):
    path,pin=save(tmp_path,profile);assert critical.metadata_profile(path,pin)==profile
    with pytest.raises(ValueError,match='PROFILE_PIN'):critical.load_profile(path,'0'*64)
    path.chmod(0o644)
    with pytest.raises(ValueError):critical.load_profile(path,pin)
    profile['expires_at']='2000-01-01T00:00:00Z';path,pin=save(tmp_path,profile)
    assert critical.load_profile(path,pin,active=False)==profile
    profile['expires_at']='bad';path,pin=save(tmp_path,profile)
    with pytest.raises(ValueError):critical.load_profile(path,pin,active=False)


def test_catalog_checks_are_metadata_only_and_never_arm_effects(profile,monkeypatch,tmp_path):
    path,pin=save(tmp_path,profile)
    monkeypatch.setattr(critical,'_operator',lambda *a,**k:({'id':'synthetic-campaign','head_epoch':1},{}))
    monkeypatch.setattr(approved,'_approval',lambda p:{'synthetic':'approved metadata only'})
    monkeypatch.setattr(critical.serving,'_document',lambda:pytest.fail('catalog opened serving/adapter authority'))
    monkeypatch.setattr(safety,'readiness',lambda:pytest.fail('catalog requested provider health'))
    monkeypatch.setattr(safety,'scan',lambda *a,**k:pytest.fail('catalog requested a scan'))
    value=critical.preflight_metadata(None,critical.metadata_profile(path,pin))
    assert value['admission_granted']is False and value['engineering_only']is True


def test_opaque_catalog_is_private_filtered_metadata_without_provider_or_adapter_access(profile,tmp_path,monkeypatch):
    path,pin=save(tmp_path,profile);catalog=tmp_path/'synthetic-catalog.json'
    value={'schema_version':critical.SCHEMA+'-catalog','profiles':[{'id':'approved-opaque-id','path':str(path),'sha256':pin}]}
    catalog.write_text(json.dumps(value));catalog.chmod(0o600);monkeypatch.setenv(critical.CATALOG_ENV,str(catalog))
    monkeypatch.setattr(critical,'preflight_metadata',lambda *a:{'engineering_only':True})
    monkeypatch.setattr(safety,'readiness',lambda:pytest.fail('GET called provider'))
    monkeypatch.setattr(critical.serving,'_document',lambda:pytest.fail('GET opened adapter authority'))
    own=critical.catalog_status(None,profile['scope']['workspace_id'],profile['scope']['operator_id'])
    assert len(own['profiles'])==1 and own['profiles'][0]['id']=='approved-opaque-id'
    assert own['scientific_training_admitted']is False and str(path)not in json.dumps(own)
    assert critical.catalog_status(None,'foreign-workspace','foreign-operator')['profiles']==[]


@pytest.mark.parametrize('damage',[None,'path','approval','session','boolean_head','unknown_profile'])
def test_catalog_admission_accepts_only_opaque_id_and_exact_original_operator_session(profile,monkeypatch,damage):
    body={'request_id':'request-one','profile_id':'approved-opaque-id','expected_head_epoch':1}
    user={'user_id':profile['scope']['operator_id'],'token_hash':profile['session_hash']};calls=[]
    if damage=='path':body['path']='/unapproved/caller/path'
    elif damage=='approval':body['quality_qualified']=True
    elif damage=='session':user['token_hash']='0'*64
    elif damage=='boolean_head':body['expected_head_epoch']=True
    elif damage=='unknown_profile':body['profile_id']='not-approved'
    monkeypatch.setattr(critical,'catalog',lambda:{'profiles':[{'id':'approved-opaque-id','path':'server-owned-private','sha256':'f'*64}]})
    monkeypatch.setattr(critical,'metadata_profile',lambda *a:deepcopy(profile))
    returned={'id':'original','campaign_id':profile['scope']['campaign_id'],'head_epoch':1,'status':'pending',
        'error_code':None,'experiment_id':None,'config_sha256':'a'*64,'request_id':'request-one','config':{'profile':profile}}
    def admit(*args,**kwargs):calls.append((args,kwargs));return deepcopy(returned)
    monkeypatch.setattr(critical,'admit',admit)
    if damage:
        with pytest.raises(ValueError):critical.admit_catalog(None,user,{'id':profile['scope']['workspace_id']},body)
        assert calls==[]
    else:
        result=critical.admit_catalog(None,user,{'id':profile['scope']['workspace_id']},body)
        assert result['id']=='original'and 'config'not in result and 'profile'not in result
        assert calls[0][0]==('server-owned-private','f'*64)and calls[0][1]['request_id']=='request-one'


class Result:
    def __init__(self,row=None,rows=None):self.row=row;self.rows=rows
    def fetchone(self):return deepcopy(self.row)
    def fetchall(self):return deepcopy(self.rows if self.rows is not None else[self.row]if self.row else[])


def transaction_for(monkeypatch,conn):
    @contextmanager
    def tx():yield conn
    monkeypatch.setattr(critical,'transaction',tx)


@pytest.mark.parametrize('damage',[None,'request','id','profile','operator','collision'])
def test_request_and_original_owner_are_status_only_before_provider_or_adapter(profile,monkeypatch,damage):
    prior={'id':profile['action_id'],'profile_sha256':'f'*64,'request_id':'request-one','operator_id':profile['scope']['operator_id'],'status':'unknown'}
    if damage=='collision':rows=[prior,deepcopy(prior)]
    else:
        rows=[prior]
        if damage:prior[{'request':'request_id','id':'id','profile':'profile_sha256','operator':'operator_id'}[damage]]='changed'
    class SQL:
        def execute(self,*args):return Result(rows=rows)
    transaction_for(monkeypatch,SQL())
    monkeypatch.setattr(critical.crypto,'seal_json',lambda v,**k:deepcopy(v))
    monkeypatch.setattr(critical,'load_profile',lambda *a,**k:profile)
    monkeypatch.setattr(critical,'_operator',lambda *a,**k:None)
    monkeypatch.setattr(critical,'preflight',lambda *a:pytest.fail('duplicate opened adapter bytes'))
    monkeypatch.setattr(safety,'readiness',lambda:pytest.fail('duplicate called health'))
    if damage:
        with pytest.raises(ValueError,match='ORIGINAL_STATUS_ONLY'):critical.admit('synthetic-path','f'*64,request_id='request-one')
    else:assert critical.admit('synthetic-path','f'*64,request_id='request-one')==prior


def test_alias_profile_and_budget_namespace_do_not_change_consumed_case_owner(profile):
    original=critical._owner(profile);profile=deepcopy(profile)
    profile['action_id']='alias';profile['scope']['source_pair_id']='alias-pair'
    profile['scope']['budget_scope_digest']='0'*64;profile['budgets']['max_wall_seconds']=7200
    assert critical._owner(profile)==original
    profile['approval']['request_sha256']='1'*64
    assert critical._owner(profile)!=original


@pytest.mark.parametrize('revoked',[None,'profile','approval','serving','credits'])
def test_normal_admission_rechecks_metadata_after_health_before_single_bounded_insert(profile,monkeypatch,revoked):
    state=SimpleNamespace(in_tx=False,profile_reads=0,inserted=[],health=0);expiry=now()+timedelta(minutes=4)
    initial={'profile':profile,'body':{'project_id':'synthetic-project'},'source_pair':{'runtime':{'physical_device':0}},
        'serving_authority_sha256':'a'*64,'license_sha256':'b'*64,'authorization_stepup_expires_at':expiry.isoformat()}
    class SQL:
        def execute(self,q,args=()):
            if q.startswith('SELECT * FROM '+critical.TABLE):return Result(rows=[])
            if q.startswith('SELECT * FROM workspaces'):return Result({'id':profile['scope']['workspace_id']})
            if q.startswith('SELECT id FROM workspaces')or q.startswith('SELECT workspace_id FROM projects'):return Result()
            if q.startswith('INSERT INTO '+critical.TABLE):
                state.inserted.append(args)
                return Result({'id':args[0],'config':args[8].obj,'config_sha256':args[9],'profile_sha256':args[10]})
            pytest.fail(q)
    @contextmanager
    def tx():
        state.in_tx=True
        try:yield SQL()
        finally:state.in_tx=False
    def load(*a,**k):
        state.profile_reads+=1
        if revoked=='profile'and state.profile_reads>1:raise ValueError('synthetic profile revoked')
        return deepcopy(profile)
    def health():
        assert not state.in_tx;state.health+=1
        return {'ready':True,'qualified':True,'mode':'required',**profile['scanner_binding']}
    def approval(_):
        if revoked=='approval':raise ValueError('synthetic approval revoked')
        return deepcopy(initial['body'])
    def affordability(conn,workspace,user,pair):
        assert state.in_tx and pair['budgets']=={'max_credits':405,'max_execution_seconds':3600,'max_storage_bytes':64*1024**2}
        if revoked=='credits':raise ValueError('synthetic credit shortfall')
    monkeypatch.setattr(critical,'transaction',tx);monkeypatch.setattr(critical,'load_profile',load)
    monkeypatch.setattr(critical,'_operator',lambda *a,**k:({}, {'stepup_expiry':expiry}))
    monkeypatch.setattr(critical,'preflight',lambda *a:deepcopy(initial))
    monkeypatch.setattr(approved,'_approval',approval)
    monkeypatch.setattr(critical.serving,'_document',lambda:({'runtime':initial['source_pair']['runtime']},'0'*64 if revoked=='serving'else'a'*64,'b'*64))
    monkeypatch.setattr(critical.serving,'_registered_pair',lambda *a:None)
    monkeypatch.setattr(critical.serving,'_check_affordability',affordability)
    monkeypatch.setattr(critical.crypto,'seal_json',lambda v,**k:deepcopy(v))
    monkeypatch.setattr(safety,'readiness',health)
    if revoked:
        with pytest.raises(ValueError):critical.admit('synthetic-private-path','f'*64,request_id='request-one')
        assert state.inserted==[]
    else:
        row=critical.admit('synthetic-private-path','f'*64,request_id='request-one')
        cfg=row['config'];assert row['config_sha256']==digest(cfg)and state.profile_reads==2 and len(state.inserted)==1
        start=critical.timestamp(cfg['authorization']['admitted_at']);end=critical.timestamp(cfg['authorization']['execution_expires_at'])
        assert(end-start).total_seconds()==3600 and cfg['authorization']['admitted_stepup_expires_at']==expiry.isoformat()
    assert state.health==1


@pytest.mark.parametrize('damage',[None,'serving','license','stepup','approval'])
def test_locked_admission_recheck_uses_only_current_metadata(profile,monkeypatch,damage):
    expiry=now()+timedelta(minutes=4);pair={'runtime':{'physical_device':0}}
    initial={'body':{'project_id':'synthetic-project'},'source_pair':pair,
        'serving_authority_sha256':'a'*64,'license_sha256':'b'*64,'authorization_stepup_expires_at':expiry.isoformat()}
    monkeypatch.setattr(critical,'_operator',lambda *a,**k:({}, {'stepup_expiry':expiry+timedelta(seconds=1)if damage=='stepup'else expiry}))
    monkeypatch.setattr(approved,'_approval',lambda _:{}if damage=='approval'else deepcopy(initial['body']))
    monkeypatch.setattr(critical.serving,'_document',lambda:({'runtime':pair['runtime']},'0'*64 if damage=='serving'else'a'*64,'0'*64 if damage=='license'else'b'*64))
    monkeypatch.setattr(critical.serving,'_registered_pair',lambda *a:None)
    monkeypatch.setattr(critical.serving,'_resolved_pair',lambda *a,**k:pytest.fail('locked metadata recheck opened adapter'))
    class SQL:
        def execute(self,*a):return Result()
    if damage:
        with pytest.raises(ValueError):critical._admission_metadata(SQL(),profile,initial)
    else:assert critical._admission_metadata(SQL(),profile,initial)==initial


@pytest.mark.parametrize('damage',[None,'device','adapter','head','reference','prompt','parameters','capability'])
def test_preflight_matches_genuine_approved_body_to_current_retained_candidate(profile,monkeypatch,damage):
    pair={'campaign_id':profile['scope']['campaign_id'],'head_epoch':1,'dataset_digest':profile['scope']['dataset_digest'],
        'adapter_sha256':profile['scope']['candidate_digest'],'reference_asset_id':None,'runtime':{'physical_device':0},
        'prompt':'Original synthetic studio object moves left.','parameters':{'synthetic':42}}
    body={'project_id':'synthetic-project','capability_id':'video-ltx25','input':{'prompt':pair['prompt'],'asset_ids':[]},
        'parameters':pair['parameters'],'consent':None}
    row={'id':pair['campaign_id'],'workspace_id':profile['scope']['workspace_id'],'head_epoch':1}
    if damage=='device':pair['runtime']['physical_device']=4
    elif damage=='adapter':pair['adapter_sha256']='0'*64
    elif damage=='head':pair['head_epoch']=2
    elif damage=='reference':pair['reference_asset_id']='unapproved-reference'
    elif damage=='prompt':body['input']['prompt']='unapproved prompt'
    elif damage=='parameters':body['parameters']={'synthetic':43}
    elif damage=='capability':body['capability_id']='another-video'
    monkeypatch.setattr(critical,'_operator',lambda *a,**k:(row,{'stepup_expiry':now()+timedelta(minutes=4)}))
    monkeypatch.setattr(approved,'_approval',lambda _:deepcopy(body))
    monkeypatch.setattr(critical.serving,'_document',lambda:({'runtime':pair['runtime'],'approved_pairs':[
        {'id':profile['scope']['source_pair_id'],'workspace_id':row['workspace_id']}]},'a'*64,'b'*64))
    monkeypatch.setattr(critical.serving,'_resolved_pair',lambda *a,**k:deepcopy(pair))
    monkeypatch.setattr(critical.serving,'_registered_pair',lambda *a:None)
    monkeypatch.setattr(critical.serving,'canonical_parameters',lambda p:deepcopy(p['parameters']))
    class SQL:
        def execute(self,*a):return Result()
    if damage:
        with pytest.raises(ValueError):critical.preflight(SQL(),profile)
    else:assert critical.preflight(SQL(),profile)['body']==body


@pytest.mark.parametrize('eligible',[True,False])
def test_claim_is_atomic_pending_only_and_never_requeues_started_or_expired(monkeypatch,eligible):
    calls=[]
    monkeypatch.setattr(critical.crypto,'seal_json',lambda v,**k:deepcopy(v))
    class SQL:
        def execute(self,query,args):
            calls.append((query,args))
            if query.startswith('SELECT'):return Result({'id':'original','status':'pending'})
            return Result({'id':'original','status':'claimed','worker_id':args[0],'lease_token':args[1]})
    transaction_for(monkeypatch,SQL())
    def current(*a,**k):
        if not eligible:raise ValueError('revoked')
    monkeypatch.setattr(critical,'current',current)
    value=critical.claim('synthetic-worker','original')
    assert "status='pending'"in calls[0][0]and 'SKIP LOCKED'in calls[0][0]
    assert len(calls)==2
    if not eligible:assert "status='unknown'"in calls[1][0]and 'UNSTARTED_AUTHORITY_CHANGED'in calls[1][0]
    assert(value is not None)==eligible


@pytest.mark.parametrize('row',[None,{}, {'status':'pending'}, {'status':'running'}, {'status':'unknown'},{'status':'completed'}])
def test_execute_requires_original_claim_before_files_clocks_or_scanners(monkeypatch,row):
    monkeypatch.setattr(critical,'_clock_profile',lambda _:pytest.fail('unclaimed work wrote files'))
    monkeypatch.setattr(safety,'scan',lambda *a,**k:pytest.fail('unclaimed work called scanner'))
    with pytest.raises(ValueError,match='ORIGINAL_CLAIM_REQUIRED'):critical.execute(row)


@pytest.fixture
def scan_world(profile,monkeypatch):
    state=SimpleNamespace(tx=0,calls=[],intents={},cases={},mode='allow',qualified=True,queries=[])
    row={'id':profile['action_id'],'workspace_id':profile['scope']['workspace_id'],'status':'claimed','experiment_id':None,
        'config':{'profile':profile,'body':{'input':{'prompt':'Original synthetic geometric object moves left.','asset_ids':[]},
            'capability_id':'video-ltx25','parameters':{'synthetic':True}}}}
    row['config_sha256']=digest(row['config']);state.row=row
    class SQL:
        def execute(self,q,args=()):
            state.queries.append(q)
            if q.startswith('SELECT 1 FROM '+critical.SCAN_INTENTS):return Result(state.intents.get(args[1]))
            if q.startswith('INSERT INTO '+critical.SCAN_INTENTS):
                case,phase,job,subject,intent,sha=args
                state.intents[phase]={'case_id':case,'phase':phase,'job_id':job,'subject_digest':subject,'intent':intent.obj,
                    'intent_sha256':sha,'status':'started','created_at':now()};return Result()
            if q.startswith('SELECT * FROM '+critical.TABLE):return Result(state.row)
            if q.startswith('SELECT * FROM '+critical.SCAN_INTENTS):return Result(state.intents.get(args[1]))
            if q.startswith('SELECT * FROM safety_cases'):return Result(state.cases.get(args[0]))
            if q.startswith('SELECT * FROM model_lab_experiments'):return Result(state.parent)
            if q.startswith('UPDATE '+critical.SCAN_INTENTS):
                status,receipt,sha,case,phase,intent_sha=args;target=state.intents[phase]
                assert target['status']=='started'and target['intent_sha256']==intent_sha
                target.update(status=status,receipt=receipt.obj,receipt_sha256=sha,finished_at=now());return Result({'phase':phase})
            if q.startswith('UPDATE '+critical.TABLE):
                if "SET status='scanning'"in q:state.row['status']='scanning'
                elif 'status=%s,input_safety_case_id' in q:
                    state.row.update(status=args[0],input_safety_case_id=args[1],receipt=args[2].obj if args[2]else None,receipt_sha256=args[3])
                elif "status='unknown'"in q:state.row['status']='unknown'
                else:pytest.fail(q)
                return Result()
            pytest.fail(q)
    sql=SQL()
    @contextmanager
    def tx():
        state.tx+=1
        try:yield sql
        finally:state.tx-=1
    monkeypatch.setattr(critical,'transaction',tx)
    monkeypatch.setattr(critical,'current',lambda conn,subject,**k:deepcopy(state.row))
    monkeypatch.setattr(critical.crypto,'seal_json',lambda v,**k:deepcopy(v))
    monkeypatch.setattr(critical.crypto,'open_json',lambda v,**k:deepcopy(v))
    def scan(subject,**kwargs):
        assert state.tx==0 and state.intents['input']['status']=='started'
        state.calls.append(kwargs['phase'])
        if state.mode=='raise':raise TimeoutError('synthetic original interrupted')
        return safety.Decision(state.mode,'allowed'if state.mode=='allow'else'safety_block','synthetic-policy','synthetic-release',state.qualified)
    def record(conn,decision,**kwargs):
        ident='synthetic-input-policy'
        state.cases[ident]={**decision.public(),**kwargs,'id':ident,'job_id':None,'created_at':now(),'expires_at':now()+timedelta(hours=1)}
        return safety.Decision(**{**decision.public(),'case_id':ident})
    monkeypatch.setattr(safety,'scan',scan);monkeypatch.setattr(safety,'record',record)
    state.sql=sql;return state


@pytest.mark.parametrize('status,qualified,expected',[('allow',True,'input_allowed'),('block',True,'input_blocked'),
    ('review',False,'unknown'),('allow',False,'unknown')])
def test_original_scan_is_committed_before_rpc_and_denial_has_no_generation(scan_world,status,qualified,expected):
    w=scan_world;w.mode=status;w.qualified=qualified
    assert critical.scan_input(deepcopy(w.row))==expected and w.calls==['input']
    assert w.intents['input']['status']==('incomplete'if expected=='unknown'else'completed')
    assert w.row.get('experiment_id')is None
    if expected=='input_blocked':
        assert w.row['receipt']['generation_performed']is False and w.row['receipt']['whole_case_budget_coverage']is False
    with pytest.raises(ValueError,match='INPUT_STATUS_ONLY'):critical.scan_input(deepcopy(w.row))
    assert w.calls==['input']


def test_interrupted_original_scan_never_retries_even_if_provider_recovers(scan_world):
    w=scan_world;w.mode='raise'
    with pytest.raises(TimeoutError):critical.scan_input(deepcopy(w.row))
    assert w.row['status']=='unknown'and w.intents['input']['status']=='started'
    w.mode='allow'
    with pytest.raises(ValueError,match='INPUT_STATUS_ONLY'):critical.scan_input(deepcopy(w.row))
    assert w.calls==['input']


@pytest.mark.parametrize('raw_status,qualified,stored_status',[('allow',True,'allow'),('allow',False,'allow'),('review',False,'allow'),('block',True,'allow')])
def test_output_requires_exact_original_qualified_raw_return_not_dedup_upgrade(raw_status,qualified,stored_status):
    ticket={'raw':None};job={'_critical_scanner_clock':ticket}
    raw=safety.Decision(raw_status,'allowed','policy','release',qualified)
    critical.observe_scan_return(ticket,raw)
    decision=safety.Decision(stored_status,'allowed','policy','release',True,'original-policy')
    if raw_status=='allow'and qualified:
        critical.validate_output_return(None,job,decision);assert ticket['decision']==decision
    else:
        with pytest.raises(ValueError,match='OUTPUT_RAW_DOWNGRADE'):critical.validate_output_return(None,job,decision)
    with pytest.raises(ValueError,match='SECOND_SCAN_RETURN'):critical.observe_scan_return(ticket,raw)


def test_input_denial_finishes_only_original_scan_and_never_calls_parent_or_full_case_finish(scan_world,monkeypatch):
    from . import model_lab_coordinator_timing as clock
    w=scan_world;w.mode='block';row=deepcopy(w.row);events=[]
    monkeypatch.setattr(critical,'_clock_profile',lambda _:('synthetic-derived-observer','f'*64))
    monkeypatch.setattr(clock,'begin_engineering_critical',lambda _:object())
    monkeypatch.setattr(clock,'incomplete',lambda ticket,code:events.append(code))
    monkeypatch.setattr(clock,'finish',lambda _:pytest.fail('input denial is not full native workload'))
    monkeypatch.setattr(critical,'prepare_parent',lambda _:pytest.fail('denial admitted native generation'))
    result=critical.execute(row)
    assert result['whole_case_budget_coverage']is False and result['generation_performed']is False
    assert events==['CRITICAL_ENGINEERING_INPUT_DENIED']and w.calls==['input']


def test_completed_parent_waits_for_worker_scanner_ack_before_case_proof_resolution(profile,monkeypatch):
    from . import model_lab_coordinator_timing as clock
    row={'id':'synthetic-original','status':'claimed','config':{'profile':profile}};events=[];closed=[]
    class SQL:
        def execute(self,q,args=()):
            if q.startswith('SELECT * FROM model_lab_experiments'):return Result({'id':'synthetic-parent','status':'completed'})
            if q.startswith('SELECT id,receipt_sha256 FROM model_lab_coordinator_intents'):return Result({'id':'original-clock','receipt_sha256':'a'*64})
            pytest.fail(q)
    transaction_for(monkeypatch,SQL());monkeypatch.setattr(critical,'current',lambda *a,**k:deepcopy(row))
    monkeypatch.setattr(critical,'_clock_profile',lambda _:('synthetic-observer','b'*64))
    monkeypatch.setattr(clock,'begin_engineering_critical',lambda _:object())
    monkeypatch.setattr(critical,'scan_input',lambda _:'input_allowed')
    monkeypatch.setattr(critical,'prepare_parent',lambda _:'synthetic-parent')
    monkeypatch.setattr(critical,'coordinator_snapshot',lambda *a,**k:({'synthetic-scope':True},{}))
    def finish(_):events.append('canonical-worker-scanner-cleanup-ack');return {'status':'completed'}
    def proof(*a):
        assert events==['canonical-worker-scanner-cleanup-ack'];events.append('proof');return {'original_critical_scanner_calls':2}
    monkeypatch.setattr(clock,'finish',finish);monkeypatch.setattr(critical,'case_proof',proof)
    monkeypatch.setattr(critical,'_close',lambda row,status,receipt:closed.append((status,receipt)))
    result=critical.execute(row)
    assert events==['canonical-worker-scanner-cleanup-ack','proof']and closed[0][0]=='completed'
    assert result['coordinator_reference']=={'receipt_id':'original-clock','receipt_sha256':'a'*64}
    assert result['quality_qualified']is False and result['release_qualified']is False


@pytest.mark.parametrize('damage',[None,'input_block','input_unqualified','output_job','old_policy','old_row',
    'wrong_subject','changed_intent','changed_receipt','missing_cleanup','parent_not_complete','two_candidates'])
def test_whole_case_requires_two_original_allowed_policy_clocks_and_one_completed_candidate(scan_world,monkeypatch,damage):
    from . import model_lab_campaign_safety as protected, model_lab_production_jobs as bridge
    w=scan_world;row=w.row;row.update(status='running',experiment_id='synthetic-parent',input_safety_case_id='synthetic-input-policy')
    w.parent={'id':'synthetic-parent','status':'completed'}
    output_sha='a'*64;outcome={'resolved':True,'outcome':'output_allow','safety_case_id':'synthetic-output-policy','output_sha256':output_sha}
    children=[{'id':'synthetic-native-child','state':'completed'}]
    for phase in ['input','output']:
        subject=critical.subject(row['config']['body'])if phase=='input'else output_sha
        job=children[0]['id']if phase=='output'else None
        created=now()-timedelta(seconds=2);finished=now();policy='synthetic-'+phase+'-policy'
        raw={'status':'allow','reason_code':'allowed','policy_version':'synthetic-policy','scanner_release':'synthetic-release','qualified':True}
        intent={'schema_version':critical.SCHEMA+'-scan','collection_id':row['id'],'collection_config_sha256':row['config_sha256'],
            'phase':phase,'subject_digest':subject,'job_id':job,'source_sha256':'b'*64,'process':critical.process_identity(),
            'start_ns':1000000000,'scanner_binding':row['config']['profile']['scanner_binding'],'max_wall_seconds':600}
        value={'schema_version':critical.SCHEMA+'-scan','status':'completed','intent_sha256':digest(intent),'raw_return':raw,
            'safety_case_id':policy,'process':intent['process'],'source_sha256':'b'*64,'start_ns':1000000000,'end_ns':1250000000,
            'wall_seconds':.25,'cleanup_acknowledged':True,'quality_qualified':False,'release_qualified':False}
        w.intents[phase]={'case_id':row['id'],'phase':phase,'job_id':job,'subject_digest':subject,'status':'completed','intent':intent,
            'intent_sha256':digest(intent),'receipt':value,'receipt_sha256':digest(value),'created_at':created,'finished_at':finished}
        w.cases[policy]={**raw,'id':policy,'phase':phase,'subject_digest':subject,'job_id':job,'created_at':created+timedelta(seconds=1)}
    if damage=='input_block':w.intents['input']['receipt']['raw_return']['status']='block'
    elif damage=='input_unqualified':w.intents['input']['receipt']['raw_return']['qualified']=False
    elif damage=='output_job':w.cases['synthetic-output-policy']['job_id']='foreign-native-child'
    elif damage=='old_policy':w.cases['synthetic-input-policy']['scanner_release']='old-policy'
    elif damage=='old_row':w.cases['synthetic-input-policy']['created_at']=now()-timedelta(days=1)
    elif damage=='wrong_subject':w.cases['synthetic-output-policy']['subject_digest']='0'*64
    elif damage=='changed_intent':w.intents['output']['intent']['collection_id']='another-original'
    elif damage=='changed_receipt':w.intents['output']['receipt']['wall_seconds']=.001
    elif damage=='missing_cleanup':w.intents['output']['receipt']['cleanup_acknowledged']=False
    elif damage=='parent_not_complete':w.parent['status']='failed'
    elif damage=='two_candidates':children.append({'id':'another-native-child','state':'completed'})
    monkeypatch.setattr(protected,'protected_outcome',lambda *a:deepcopy(outcome))
    monkeypatch.setattr(bridge,'_children',lambda *a:deepcopy(children))
    monkeypatch.setattr(safety,'_required_binding',lambda:('synthetic-policy','synthetic-release'))
    if damage:
        with pytest.raises(ValueError):critical.case_proof(w.sql,{'collection_id':row['id']})
    else:
        proof=critical.case_proof(w.sql,{'collection_id':row['id']})
        assert proof['original_critical_scanner_calls']==2 and proof['canonical_outcome_sha256']==digest(outcome)
