"""CPU-only checks for the campaign's hard caps and statistical denominators."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pytest

SOURCE=Path(__file__).with_name('campaign.py')
spec=importlib.util.spec_from_file_location('bounded_music_campaign',SOURCE)
campaign=importlib.util.module_from_spec(spec)
spec.loader.exec_module(campaign)

def test_predeclared_cohort_has_exact_authorized_mix_and_budget():
    rows=campaign.plan_cases()
    assert len(rows)==200
    assert sum(r['kind']=='instrumental' for r in rows)==100
    assert sum(r['kind']=='lyrics' for r in rows)==100
    assert len({r['parameters']['seed'] for r in rows})==200
    assert sum(r['parameters']['duration_seconds'] for r in rows)==12000
    assert sum(r['maximum_credits'] for r in rows)==10000

def test_extra_attempt_cannot_fit_authorized_caps():
    rows=campaign.plan_cases();extra=deepcopy(rows[-1]);extra['index']=200
    with pytest.raises(ValueError):campaign.validate_budget(rows+[extra])

@pytest.mark.parametrize('field,value',[('duration_seconds',61),('inference_steps',4)])
def test_profile_cannot_silently_change_to_fit_the_window(field,value):
    rows=campaign.plan_cases();rows[0]['parameters'][field]=value
    with pytest.raises(ValueError):campaign.validate_budget(rows)

def test_changed_price_is_rejected_before_admission():
    rows=campaign.plan_cases();rows[0]['maximum_credits']=51
    with pytest.raises(ValueError):campaign.validate_budget(rows)

def test_wilson_full_cohort_and_one_failure_keep_honest_lower_bound():
    assert campaign.wilson(200,200)['lower']>.98
    assert campaign.wilson(199,200)['lower']<.98
    assert campaign.wilson(0,0) is None
    with pytest.raises(ValueError):campaign.wilson(201,200)

def test_not_admitted_cases_do_not_disappear_into_a_complete_cohort():
    record={'cases':[{'job_id':str(i),'technical_valid':True,'observed_state':'completed','outcome':'completed_verified','admission_to_terminal_client_seconds':2.0}for i in range(199)]}
    record['cases'].append({'outcome':'not_admitted'})
    result=campaign.summarize(record)
    assert result['admitted']==199 and result['not_admitted']==1
    assert result['technical_yield']==1
    assert result['cohort_complete']is False
    assert result['bounded_warm_technical_yield_98_percent_lower_ci_met']is False

def test_fail_cancel_and_partial_remain_in_admitted_yield_denominator():
    rows=[{'job_id':str(i),'technical_valid':state=='completed','observed_state':state,'outcome':state,'admission_to_terminal_client_seconds':2.0}for i,state in enumerate(['completed','failed','cancelled','partial'])]
    result=campaign.summarize({'cases':rows})
    assert result['admitted']==4 and result['technical_valid']==1
    assert result['technical_yield']==.25
    assert result['terminal_states']=={'completed':1,'failed':1,'cancelled':1,'partial':1}

def test_latency_uses_disclosed_nearest_rank():
    assert campaign.percentile(list(range(1,201)),.95)==190
    assert campaign.percentile([], .95) is None
