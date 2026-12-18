"""Controller exceptions admit only the authenticated child, never siblings."""
from contextlib import contextmanager
from copy import deepcopy
import pytest
from infra.gpu import two_a100 as controller
from services.api import db,model_lab_production_jobs as bridge


class Cursor:
    def __init__(self,rows):self.rows=rows
    def fetchall(self):return self.rows
    def fetchone(self):return self.rows[0]if self.rows else None


@pytest.fixture
def scope(monkeypatch):
    value={'jobs':[{'id':'original-child','payload':{'route':'native-story-video','resource_pool_id':'gpu-media','internal_purpose':'model_lab_production'}}],
           'actions':[{'action_id':'original-action','execution_state':'running'}],'checks':[],'allowed':True}
    class Connection:
        def execute(self,sql,args=()):
            if 'SELECT id,payload FROM jobs'in sql:return Cursor(value['jobs'])
            if "to_regclass('native_training_actions')"in sql:return Cursor([{'name':None}])
            if "to_regclass('model_lab_native_actions')"in sql:return Cursor([{'name':'model_lab_native_actions'}])
            if 'FROM model_lab_native_actions WHERE device='in sql:return Cursor(value['actions'])
            return Cursor([])
    @contextmanager
    def transaction():yield Connection()
    def check(kind):
        def validate(conn,job_id,action_id):
            value['checks'].append((kind,job_id,action_id));return value['allowed']
        return validate
    monkeypatch.setattr(db,'transaction',transaction)
    monkeypatch.setattr(bridge,'validate_switch_scope',check('positive'))
    monkeypatch.setattr(bridge,'validate_cleanup_scope',check('cleanup'))
    return value


def idle(**changes):
    args={'device':4,'active_job_id':'original-child','training_action_id':'original-action'}
    args.update(changes);return controller.idle(**args)


def test_only_authenticated_original_child_is_excluded_from_idle_check(scope):
    idle();assert scope['checks']==[('positive','original-child','original-action')]
    sibling=deepcopy(scope['jobs'][0]);sibling['id']='another-child';scope['jobs'].append(sibling)
    with pytest.raises(RuntimeError):idle()


@pytest.mark.parametrize('damage',['rejected','not-true','no-job','wrong-job','wrong-device','wrong-purpose','other-native-action'])
def test_no_general_bypass_for_claimed_private_evaluation(scope,damage):
    kwargs={}
    if damage=='rejected':scope['allowed']=False
    elif damage=='not-true':scope['allowed']=1
    elif damage=='no-job':kwargs['active_job_id']=None
    elif damage=='wrong-job':kwargs['active_job_id']='another-child'
    elif damage=='wrong-device':kwargs.update(device=0,cleanup_only=True)
    elif damage=='wrong-purpose':scope['jobs'][0]['payload']['internal_purpose']='other-purpose'
    elif damage=='other-native-action':scope['actions'].append({'action_id':'other-action','execution_state':'running'})
    with pytest.raises(RuntimeError):idle(**kwargs)


def test_uncertainty_allows_only_original_status_and_restore_scope(scope):
    scope['actions'][0]['execution_state']='uncertain'
    with pytest.raises(RuntimeError):idle()
    idle(cleanup_only=True)
    assert scope['checks'][-1]==('cleanup','original-child','original-action')
    with pytest.raises(RuntimeError):idle(cleanup_only=True,active_job_id=None)
