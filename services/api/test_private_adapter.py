"""Real PostgreSQL custody with a stubbed private registry and CPU bridge.

Actual model/container evidence is recorded separately in private-adapter/.
"""
from copy import deepcopy
import pytest
from fastapi import HTTPException
from .test_operations import environment
from . import billing, capacity, db, jobs, rights, runtime_cleanup, safety, worker
from ml import private_client, private_registry


@pytest.fixture
def private_world(environment, monkeypatch):
    state={'allowed':True, 'namespace':'workspaceA', 'calls':0, 'purges':[]}
    cap={'id':'text-private-smollm','mode':'text','name':'Private fixture','label':'Private fixture',
         'model_id':'HuggingFaceTB/SmolLM2-135M-Instruct','release_id':'private-release-'+'a'*24,
         'route':'trained-private-smollm-cpu','workspace_namespace':'workspaceA',
         'environment_profile':'cpu-private-pretrained-staging','price_credits':20,
         'checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64,
         'available':True,'qualified':False,'readiness':'dev_ready','languages':['en'],
         'inputs':['text'],'outputs':['text'],'external':False,'paid_only':False,
         'provider':None,'provider_details':{},'retention_days':1,
         'limits':{'max_input_tokens':1024,'max_output_tokens':128},
         'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':128,'default':32}}}
    class Registry:
        def assert_allowed(self, release, namespace, checkpoint_digest=None):
            if not state['allowed'] or namespace!=state['namespace']:raise ValueError('withdrawn')
            return cap
        def dependencies(self,*args):return {'source_ids':['original-source','deployment-source'],'account_ids':['owner']}
    monkeypatch.setattr(private_registry,'configured',lambda:Registry())
    monkeypatch.setattr(private_registry,'capabilities',lambda retention,workspace:[deepcopy(cap)] if workspace=='workspaceA' else [])
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','synthetic','policy-v1','scanner-v1',True))
    def generate(prompt,parameters,**kwargs):
        state['calls']+=1
        kwargs['on_token']('Actual bridge stub output')
        return {'text':'Actual bridge stub output','usage':{'input_tokens':4,'output_tokens':6,'total_tokens':10},'provenance':{'synthetic':False}}
    monkeypatch.setattr(private_client,'generate',generate)
    monkeypatch.setattr(private_client,'purge',lambda *args:state['purges'].append(args) or True)
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('private-project','workspaceA','Private test')")
        billing.grant(conn,'workspaceA','allowance',100,'private-test')
        from .identity import token_hash
        conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,result) VALUES('admin_private_seed','operator',%s,'private-seed',%s,'private.verify_fixture',%s,'completed',%s)",
                     (token_hash(environment['sessions']['operator']['token']),'a'*64,
                      db.jsonb({'workspace_id':'workspaceA','source_release_id':'pretrained-release-'+'a'*16}),
                      db.jsonb({'workspace_namespace':'workspaceA','release_id':cap['release_id'],'checkpoint_digest':cap['checkpoint_digest'],'actual_cpu_output':True})))
    def quote(**changes):
        body={'project_id':'private-project','capability_id':cap['id'],'mode_group':'text','task_type':'text','selection':'explicit',
              'input':{'prompt':'hello tulshe'},'parameters':{'max_output_tokens':12}}
        body.update(changes)
        with db.transaction() as conn:
            ws=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn,ws,{'user_id':'owner'},body)
    def admit(q):
        with db.transaction() as conn:
            ws=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn,ws,{'user_id':'owner'},q['id'],'private-'+q['id'])
    return {**environment,'state':state,'cap':cap,'quote':quote,'admit':admit}


def test_namespace_and_short_retention_are_frozen_and_cpu_capacity_reserved(private_world):
    q=private_world['quote']()
    assert q['workspace_namespace']=='workspaceA' and q['retention_days']==1
    req=capacity.requirements(q)
    assert req['pool_id']=='cpu-trained' and req['estimated_gpu_millis']==0
    assert private_world['state']['calls']==0


@pytest.mark.parametrize('change',[
    {'input':{'prompt':'hello','asset_ids':['foreign']}},
    {'input':{'prompt':'hello','lyrics':'unsupported'}},
    {'parameters':{'max_output_tokens':129}},
    {'parameters':{'seed':42}},
])
def test_private_options_fail_before_generation_or_reservation(private_world,change):
    with pytest.raises(HTTPException):private_world['quote'](**change)
    assert private_world['state']['calls']==0
    with db.transaction() as conn:assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


def test_withdrawal_between_quote_and_admission_has_no_hold(private_world):
    q=private_world['quote']();private_world['state']['allowed']=False
    with pytest.raises(HTTPException):private_world['admit'](q)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


def test_private_job_dispatch_settlement_and_purge_are_single_attempt(private_world):
    q=private_world['quote']();job=private_world['admit'](q)
    assert private_world['admit'](q)['id']==job['id']
    claimed=worker.claim(job_id=job['id']);assert claimed
    worker.execute(claimed)
    with db.transaction() as conn:
        row=jobs.internal_job(conn,'workspaceA',job['id'])
        assert row['state']=='completed' and row['charged_credits']==20
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['done']
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    assert private_world['state']['calls']==1
    assert runtime_cleanup.cleanup()==1 and runtime_cleanup.cleanup()==0
    assert private_world['state']['purges']==[(job['id'],'workspaceA',q['release_id'])]


@pytest.mark.parametrize('subject', ['original-source','deployment-source','owner'])
def test_pending_source_or_owner_withdrawal_blocks_before_file_consumer(private_world,subject):
    q=private_world['quote']()
    with db.transaction() as conn:
        if subject=='owner':rights.enqueue_account(conn,subject)
        else:rights.enqueue_asset(conn,'workspaceA',[subject])
        assert rights.withdrawn(conn,q)
    with pytest.raises(HTTPException):private_world['admit'](q)


def test_withdrawal_during_output_moderation_refunds_and_masks_output(private_world,monkeypatch):
    q=private_world['quote']();job=private_world['admit'](q)
    def output(*args,**kwargs):
        private_world['state']['allowed']=False
        return safety.Decision('allow','synthetic','policy-v1','scanner-v1',True)
    monkeypatch.setattr(safety,'check_output',output)
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row=jobs.internal_job(conn,'workspaceA',job['id'])
        assert row['state']=='failed' and row['charged_credits']==0 and row['output_text']=='' and row['result'] is None
        assert row['error']['code']=='release_withdrawn'
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
    assert private_world['state']['calls']==1


@pytest.mark.parametrize('withdrawn',[False,True])
def test_public_stop_preserves_native_zero_charge_and_withdrawal_fence(private_world,withdrawn):
    from fastapi.testclient import TestClient
    from .main import app
    q=private_world['quote']();job=private_world['admit'](q)
    with db.transaction() as conn:
        conn.execute("UPDATE jobs SET state='processing',output_text='Saved private prefix' WHERE id=%s",(job['id'],))
    private_world['state']['allowed']=not withdrawn
    with TestClient(app) as client:
        response=client.post('/v1/jobs/'+job['id']+'/stop',headers=private_world['headers']())
    assert response.status_code==200,response.text
    assert response.json()['charged_credits']==0
    with db.transaction() as conn:
        row=jobs.internal_job(conn,'workspaceA',job['id'])
        assert row['state']==('failed' if withdrawn else 'partial')
        assert row['output_text']==('' if withdrawn else 'Saved private prefix')
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0
