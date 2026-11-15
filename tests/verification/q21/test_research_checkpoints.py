"""Independent transactional research replay/budget/fencing checks, no inference."""
from concurrent.futures import ThreadPoolExecutor
import copy,hashlib,json
import pytest
from services.api import research_checkpoint as checkpoint,worker
from services.research.model import _model_stage,checked_plan,component_pins

HASH=hashlib.sha256(b'Independent synthetic immutable stage input').hexdigest()
USAGE={'input_tokens':41,'output_tokens':12,'total_tokens':53,'authoritative':True}


def test_completed_stage_recovers_encrypted_without_second_dispatch_or_mutation(model_job):
    h,job,_=model_job;intent,complete=checkpoint.callbacks(job);calls=[]
    def generate(*args,**kwargs):
        calls.append(kwargs)
        return {'text':json.dumps({'queries':['synthetic solar storage question']}),'usage':USAGE}
    for _ in range(2):
        stages=[]
        result=_model_stage('plan','Independent synthetic planner question',lambda v:checked_plan(v,2),job_id=job['id'],workspace_id=h.workspace_id,cancelled=lambda:False,intent=intent,complete=complete,stages=stages,generate=generate)
        assert result=={'queries':['synthetic solar storage question']}
    assert len(calls)==1 and stages[0]['state']=='checkpoint_recovered'
    with h.db() as conn:
        stored=conn.execute('SELECT * FROM research_stages WHERE job_id=%s',(job['id'],)).fetchone()
    assert 'synthetic solar storage question' not in str(stored['result_ciphertext'])
    assert stored['state']=='completed' and stored['usage']==USAGE
    with pytest.raises(checkpoint.StageConflict):intent('plan','f'*64,component_pins())
    with pytest.raises(checkpoint.StageConflict):complete('plan',stored['request_hash'],component_pins(),{'ok':False},USAGE)


def test_uncertain_stage_and_unrecognized_third_stage_never_create_another_intent(model_job):
    h,job,_=model_job;intent,_=checkpoint.callbacks(job);pins=component_pins()
    assert intent('plan',HASH,pins)=={'state':'new'}
    with pytest.raises(checkpoint.StageUncertain):intent('plan',HASH,pins)
    assert intent('synthesis',HASH,pins)=={'state':'new'}
    with pytest.raises(ValueError):intent('third-model-call',HASH,pins)
    with h.db() as conn:assert conn.execute('SELECT count(*) n FROM research_stages WHERE job_id=%s',(job['id'],)).fetchone()['n']==2


def test_changed_component_pins_and_cross_workspace_context_fail_before_checkpoint(model_job):
    h,job,_=model_job;intent,_=checkpoint.callbacks(job);changed=copy.deepcopy(component_pins());changed['language_model']['template_digest']='0'*64
    with pytest.raises(ValueError):intent('plan',HASH,changed)
    _,foreign,_=h.new_actor();wrong=copy.deepcopy(job);wrong['workspace_id']=foreign
    foreign_intent,_=checkpoint.callbacks(wrong)
    with pytest.raises(Exception) as rejected:foreign_intent('plan',HASH,component_pins())
    assert getattr(rejected.value,'status',getattr(rejected.value,'status_code',None))==404
    with h.db() as conn:assert conn.execute('SELECT count(*) n FROM research_stages').fetchone()['n']==0


@pytest.mark.parametrize('usage',[
    {'input_tokens':True,'output_tokens':1,'total_tokens':2,'authoritative':True},
    {'input_tokens':1,'output_tokens':1,'total_tokens':3,'authoritative':True},
    {'input_tokens':2001,'output_tokens':1,'total_tokens':2002,'authoritative':True},
    {'input_tokens':1,'output_tokens':513,'total_tokens':514,'authoritative':True},
    {'input_tokens':1.0,'output_tokens':1,'total_tokens':2,'authoritative':True},
    {'input_tokens':1,'output_tokens':1,'total_tokens':2,'authoritative':False},
    {'input_tokens':1,'output_tokens':1,'total_tokens':2}])
def test_invalid_authoritative_usage_cannot_commit_a_result(model_job,usage):
    h,job,_=model_job;intent,complete=checkpoint.callbacks(job);pins=component_pins();intent('plan',HASH,pins)
    with pytest.raises(ValueError):complete('plan',HASH,pins,{'ok':True,'value':{'queries':[]}},usage)
    with h.db() as conn:assert conn.execute('SELECT state FROM research_stages').fetchone()['state']=='dispatching'


def test_concurrent_tool_reservations_survive_callback_recreation_and_never_overrun(model_job):
    h,job,_=model_job;reserve=checkpoint.tool_budget(job)
    with ThreadPoolExecutor(max_workers=8) as pool:accepted=list(pool.map(lambda _:reserve('page'),range(12)))
    assert sum(accepted)==2
    recreated=checkpoint.tool_budget(copy.deepcopy(job));assert recreated('page') is False
    assert recreated('search') is True and recreated('search') is False
    assert recreated('embedding_input',21) is True and recreated('embedding_input') is False
    assert recreated('rerank_pair',20) is True and recreated('rerank_pair') is False
    snapshot=checkpoint.budget_snapshot(job['id'])
    assert snapshot['page']=={'used':2,'ceiling':2} and snapshot['search']=={'used':1,'ceiling':1}
    for kind,units in [('unknown',1),('page',True),('page',-1)]:
        with pytest.raises(ValueError):reserve(kind,units)


def test_superseded_lease_cannot_start_commit_or_reserve_another_stage(model_job):
    h,old,queue=model_job;intent,complete=checkpoint.callbacks(old);intent('plan',HASH,component_pins())
    with h.db() as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(old['id'],))
    current=worker.claim(queue,old['id']);assert current['_lease_token']!=old['_lease_token']
    for attempt in [lambda:intent('synthesis',HASH,component_pins()),lambda:complete('plan',HASH,component_pins(),{'ok':False},USAGE),lambda:checkpoint.tool_budget(old)('page')]:
        with pytest.raises(worker.LeaseLost):attempt()
    new_intent,_=checkpoint.callbacks(current)
    with pytest.raises(checkpoint.StageUncertain):new_intent('plan',HASH,component_pins())
    assert checkpoint.tool_budget(current)('page') is True


def test_cancelled_job_stops_stage_and_tool_dispatch_without_releasing_twice(model_job):
    h,job,_=model_job;intent,complete=checkpoint.callbacks(job);intent('plan',HASH,component_pins())
    assert h.client.post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    for attempt in [lambda:intent('synthesis',HASH,component_pins()),lambda:complete('plan',HASH,component_pins(),{'ok':False},USAGE),lambda:checkpoint.tool_budget(job)('page')]:
        with pytest.raises((InterruptedError,worker.LeaseLost)):attempt()
    assert h.client.post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    with h.db() as conn:
        assert conn.execute('SELECT count(*) n FROM research_tool_budgets').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
