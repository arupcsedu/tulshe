"""Release routing transitions, independent of model loading/evaluation tests."""
import pytest
from .pretrained_registry import Registry
from .pipeline import write_json

@pytest.fixture
def registry(tmp_path,monkeypatch):
    value=Registry(tmp_path)
    # This packet tests routing state only. Separate registry suites verify
    # signatures, actual checkpoint evaluation and live warm-cell health.
    monkeypatch.setattr(value,'read',lambda ident:{'release_id':ident})
    write_json(tmp_path/'routing.json',{'current':'release_A','previous':'release_B','canary':None,'percentage':0,'paused':False,'retired':[],'warm':{'release_A':18200,'release_B':18201},'last_action':'promote'})
    return value

def test_rollback_of_canary_preserves_current_and_its_previous_target(registry):
    registry.rollout('release_B',1)
    result=registry.rollback()
    assert (result['current'],result['previous'],result['canary'],result['percentage'])==('release_A','release_B',None,0)
    assert registry.rollback()==result

def test_promote_current_clears_candidate_and_rollback_does_not_switch_baseline(registry):
    registry.rollout('release_B',25)
    result=registry.rollout('release_A',100)
    assert result['current']=='release_A' and result['canary'] is None and result['percentage']==0
    assert registry.rollback()==result

def test_full_promotion_rollback_restores_previous_once(registry):
    registry.rollout('release_B',1)
    promoted=registry.rollout('release_B',100)
    assert promoted['current']=='release_B' and promoted['previous']=='release_A'
    result=registry.rollback()
    assert result['current']=='release_A' and result['canary'] is None
    assert registry.rollback()==result

def test_first_canary_can_be_abandoned_without_previous_full_release(registry):
    state=registry.state();state['previous']=None;write_json(registry.root/'routing.json',state)
    registry.rollout('release_B',5)
    assert registry.rollback()['current']=='release_A'
