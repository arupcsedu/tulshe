"""Pure Temporal command/static-held-proof tests; no server, SQL or inference."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from threading import Event

import pytest
from temporalio.exceptions import ActivityError, CancelledError as TemporalCancelledError

from services.api import crypto
from services.worker_control import temporal_worker as temporal


def lost_activity(*, cancelled=False):
    error=ActivityError('Synthetic native activity loss',scheduled_event_id=1,started_event_id=2,
                        identity='synthetic',activity_type='execute_existing_job',activity_id='opaque',retry_state=None)
    if cancelled:error.__cause__=TemporalCancelledError('Synthetic requested cancellation')
    return error


@pytest.fixture
def v2(monkeypatch):
    patches=[]
    def patched(name):
        assert name==temporal.NATIVE_FINALIZATION_PATCH
        patches.append(name)
        return True
    monkeypatch.setattr(temporal.workflow,'patched',patched)
    monkeypatch.setattr(temporal.workflow,'now',lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    return patches


@pytest.mark.asyncio
@pytest.mark.parametrize('failure',['activity','queue-timeout','cancel'])
async def test_new_native_finalization_has_durable_retry_without_inference_retry(monkeypatch,v2,failure):
    calls=[]
    async def activity(name,*args,**options):
        calls.append((name,args,options))
        if name=='execute_existing_job':
            assert options['retry_policy'].maximum_attempts==1
            if failure=='activity':raise lost_activity()
            if failure=='cancel':raise asyncio.CancelledError()
            return temporal.QUEUE_DEADLINE_EXPIRED
        assert name=='fail_native_job'
        assert options['retry_policy'].maximum_attempts==0
        assert options['retry_policy'].maximum_interval.total_seconds()==30
        assert 'schedule_to_close_timeout' not in options
        assert options['start_to_close_timeout'].total_seconds()==30
        return 'cancelled' if failure=='cancel' else 'failed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    if failure=='cancel':
        with pytest.raises(asyncio.CancelledError):await temporal.TulsheJob().run('synthetic-native',900,True)
    else:assert await temporal.TulsheJob().run('synthetic-native',900,True)=='failed'
    assert [name for name,_args,_options in calls]==['execute_existing_job','fail_native_job']


@pytest.mark.asyncio
async def test_sdk_wrapped_native_cancellation_preserves_workflow_cancellation(monkeypatch,v2):
    calls=[]
    async def activity(name,*args,**options):
        calls.append((name,args,options))
        if name=='execute_existing_job':raise lost_activity(cancelled=True)
        assert name=='fail_native_job' and options['args']==['synthetic-native','native_cancelled']
        return 'cancelled'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    with pytest.raises(asyncio.CancelledError):await temporal.TulsheJob().run('synthetic-native',900,True)
    assert len(calls)==2


@pytest.mark.asyncio
@pytest.mark.parametrize('state',['queued','processing',temporal.NATIVE_FINALIZATION_REQUIRED,'unknown',None,False,{},[]])
async def test_active_or_unknown_native_activity_result_cannot_complete_workflow(monkeypatch,v2,state):
    names=[]
    async def activity(name,*args,**options):
        names.append(name)
        return state if name=='execute_existing_job' else 'failed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    assert await temporal.TulsheJob().run('synthetic-native',900,True)=='failed'
    assert names==['execute_existing_job','fail_native_job']


@pytest.mark.asyncio
@pytest.mark.parametrize('state',['completed','partial','failed','cancelled','validating'])
async def test_known_native_canonical_outcome_is_not_reexecuted(monkeypatch,v2,state):
    names=[]
    async def activity(name,*_args,**_options):names.append(name);return state
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    assert await temporal.TulsheJob().run('synthetic-native',900,True)==state
    assert names==['execute_existing_job']


@pytest.mark.asyncio
async def test_original_native_history_preserves_original_finalization_command(monkeypatch):
    calls=[]
    monkeypatch.setattr(temporal.workflow,'patched',lambda _name:False)
    async def activity(name,*args,**options):
        calls.append((name,args,options))
        if name=='execute_existing_job':raise lost_activity()
        return 'failed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    assert await temporal.TulsheJob().run('synthetic-old-native',900,True)=='failed'
    name,args,options=calls[1]
    assert name=='fail_native_job' and args==('synthetic-old-native',)
    assert options['retry_policy'].maximum_attempts==3
    assert options['schedule_to_close_timeout'].total_seconds()==300


@pytest.mark.asyncio
@pytest.mark.parametrize('which',['native','calculator'])
async def test_controller_financial_wait_does_not_block_temporal_event_loop(monkeypatch,which):
    entered,release=Event(),Event()
    def blocked(*_args):
        entered.set()
        assert release.wait(3)
        return 'failed'
    monkeypatch.setattr(temporal,'_fail_native_job' if which=='native' else '_finalize_calculator_job',blocked)
    finalizer=temporal.fail_native_job if which=='native' else temporal.finalize_calculator_job
    task=asyncio.create_task(finalizer('synthetic-controller'))
    try:
        for _ in range(100):
            if entered.is_set():break
            await asyncio.sleep(.01)
        assert entered.is_set() and not task.done()
        heartbeat=asyncio.create_task(asyncio.sleep(.01,result='heartbeat'))
        assert await asyncio.wait_for(heartbeat,.3)=='heartbeat'
    finally:
        release.set()
        assert await asyncio.wait_for(task,3)=='failed'


@pytest.mark.asyncio
async def test_cancel_while_sql_claim_waits_keeps_loop_alive_and_never_dispatches(monkeypatch):
    from services.api import worker
    entered,release,returned=Event(),Event(),Event()
    calls=[];heartbeats=[]
    def claim(*_args):
        entered.set()
        assert release.wait(3)
        returned.set()
        return {'id':'synthetic-claimed-job'}
    async def finalize(job_id,reason):
        calls.append((job_id,reason))
        return 'cancelled'
    monkeypatch.setattr(temporal,'_claim_existing_job',claim)
    monkeypatch.setattr(temporal,'fail_native_job',finalize)
    monkeypatch.setattr(temporal.activity,'heartbeat',lambda value:heartbeats.append(value))
    monkeypatch.setattr(worker,'execute',lambda *_args:pytest.fail('A cancelled SQL claim dispatched inference'))
    task=asyncio.create_task(temporal.execute_existing_job('synthetic-claimed-job',True))
    try:
        for _ in range(100):
            if entered.is_set():break
            await asyncio.sleep(.01)
        assert entered.is_set() and not task.done() and heartbeats==['claiming']
        assert await asyncio.wait_for(asyncio.sleep(.01,result='tick'),.3)=='tick'
        task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        assert calls==[('synthetic-claimed-job','native_cancelled')]
    finally:
        release.set()
        for _ in range(100):
            if returned.is_set():break
            await asyncio.sleep(.01)
        assert returned.is_set()


class Reply:
    def __init__(self,value):self.value=value
    def fetchone(self):return self.value


class StaticRows:
    def __init__(self,state):self.state=state;self.queries=[]
    def execute(self,query,params):
        self.queries.append((query,params))
        for table,key in [('outbox','outbox'),('quarantined_results','held'),('safety_cases','case'),('assets','asset')]:
            if 'FROM '+table+' ' in query:return Reply(self.state[key])
        raise AssertionError('Unexpected SQL in pure retained-proof fixture')


@pytest.fixture
def held(monkeypatch):
    job={'id':'synthetic-job','workspace_id':'synthetic-workspace','state':'validating','cancel_requested':False,
         'error':{'code':'safety_review_required','details':{'case_id':'synthetic-case'}},
         'payload':{'route':'native-diffusers-image','mode':'image','model_id':'synthetic-model',
                    'release_id':'synthetic-release','environment_profile':'gpu-staging','project_id':'synthetic-project'}}
    manifest={'asset_id':'synthetic-asset','workspace_id':job['workspace_id'],'job_id':job['id'],
              'project_id':'synthetic-project','mime_type':'image/png','size_bytes':100,'sha256':'a'*64}
    result={'provenance':{'model_id':'synthetic-model','release_id':'synthetic-release',
                          'environment_profile':'gpu-staging','engine':'native-diffusers-image'},'assets':[manifest]}
    state={'outbox':{'done':True,'lease_token':None,'lease_until':None},
           'held':{'asset_id':'synthetic-asset','result_ciphertext':{'fixture':'not-ciphertext'}},
           'case':{'asset_id':'synthetic-asset'},
           'asset':{'id':'synthetic-asset','workspace_id':job['workspace_id'],'project_id':'synthetic-project',
                    'mime_type':'image/png','size_bytes':100,'checksum':'a'*64,'metadata':{'manifest':deepcopy(manifest)}},
           'result':result}
    def decrypt(value,*,context):
        assert value==state['held']['result_ciphertext'] and context=='quarantined-job:synthetic-workspace:synthetic-job'
        return state['result']
    monkeypatch.setattr(crypto,'open_json',decrypt)
    return job,state


def test_static_native_hold_binds_retained_output_case_asset_and_frozen_provenance(held):
    job,state=held;conn=StaticRows(state)
    assert temporal._native_held_proof(conn,job) is True
    assert len(conn.queries)==4
    assert all('expires_at>clock_timestamp()'in query for query,_ in conn.queries if 'FROM safety_cases 'in query or 'FROM assets 'in query)


@pytest.mark.parametrize('changed',['state','cancel','case-id','active-lease','outbox-open','case-missing','case-asset',
                                    'ciphertext','release','engine','manifest-size','manifest-hash','manifest-job',
                                    'stored-manifest','asset-missing','duplicate-assets'])
def test_incomplete_or_changed_native_hold_is_not_accepted_as_recoverable(held,monkeypatch,changed):
    job,state=held
    if changed=='state':job['state']='processing'
    elif changed=='cancel':job['cancel_requested']=True
    elif changed=='case-id':job['error']['details']={}
    elif changed=='active-lease':state['outbox']['lease_token']='synthetic-token'
    elif changed=='outbox-open':state['outbox']['done']=False
    elif changed=='case-missing':state['case']=None
    elif changed=='case-asset':state['case']['asset_id']='other-asset'
    elif changed=='ciphertext':monkeypatch.setattr(crypto,'open_json',lambda *_a,**_k:(_ for _ in()).throw(ValueError('Synthetic authentication failure')))
    elif changed in {'release','engine'}:state['result']['provenance']['release_id' if changed=='release' else 'engine']='changed'
    elif changed.startswith('manifest-'):state['result']['assets'][0][{'manifest-size':'size_bytes','manifest-hash':'sha256','manifest-job':'job_id'}[changed]]='changed'
    elif changed=='stored-manifest':state['asset']['metadata']['manifest']={}
    elif changed=='asset-missing':state['asset']=None
    elif changed=='duplicate-assets':state['result']['assets']*=2
    assert temporal._native_held_proof(StaticRows(state),job) is False


@pytest.mark.parametrize('usage',[{'authoritative':True,'input_tokens':10,'output_tokens':5},
                                  {'authoritative':False,'input_tokens':10,'output_tokens':5},
                                  {'authoritative':True,'input_tokens':10,'output_tokens':0},
                                  {'authoritative':True,'input_tokens':True,'output_tokens':5}])
def test_assetless_native_text_hold_requires_original_nonempty_text_and_final_usage(held,usage):
    job,state=held;job['payload']['mode']='text';job['payload']['route']='native-vllm-text'
    state['held']['asset_id']=None;state['case']['asset_id']=None
    state['result']={'provenance':{**state['result']['provenance'],'engine':'native-vllm-text'},'text':'Synthetic retained answer.','usage':usage}
    expected=usage['authoritative']is True and type(usage['input_tokens'])is int and usage['output_tokens']>0
    assert temporal._native_held_proof(StaticRows(state),job) is expected


def test_controller_transactions_have_bounded_local_sql_waits():
    queries=[]
    class Connection:
        def execute(self,query):queries.append(query)
    temporal._controller_sql_limits(Connection())
    assert queries==["SET LOCAL lock_timeout='3s'","SET LOCAL statement_timeout='20s'"]
