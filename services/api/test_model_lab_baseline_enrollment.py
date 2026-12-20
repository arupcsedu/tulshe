"""Baseline-only software controls; no GPU, DB, weights or qualification."""
from copy import deepcopy
import pytest
from . import model_lab_qualification_enrollment as enroll
from .test_model_lab_qualification_enrollment_independent import profile


def baseline(profile):
    p=deepcopy(profile);p['schema_version']=enroll.BASELINE_PROFILE_SCHEMA
    p['native_control']={'kind':'baseline-only','optimizer_executed':False}
    p['pair_budget']['max_credits']=405;p['limits'].update(max_credits=405,max_native_operations=1)
    return p


def test_explicit_baseline_grant_counts_one_native_and_nine_agents_without_scientific_gate(profile):
    p=baseline(profile)
    assert enroll.validate_profile(p)==p and enroll.native_variants(p)==('baseline',)
    assert enroll.validate_profile(profile)==profile and enroll.native_variants(profile)==('baseline','candidate')
    p['prompts'].append({**p['prompts'][0],'sample_id':'scn09601-cam00'})
    with pytest.raises(ValueError):enroll.validate_profile(p)
    p['limits'].update(max_credits=810,max_native_operations=2,max_storage_bytes=128*1024**2)
    assert enroll.validate_profile(p)==p


@pytest.mark.parametrize('damage',['old_schema_flag','missing_control','zero_false','optimizer','credit_short','credit_pair','native_zero','new_alias'])
def test_baseline_scope_cannot_be_inferred_or_forged_from_missing_candidate(profile,damage):
    p=baseline(profile)
    if damage=='old_schema_flag':p['schema_version']=enroll.SCHEMA+'-profile'
    elif damage=='missing_control':del p['native_control']
    elif damage=='zero_false':p['native_control']['optimizer_executed']=0
    elif damage=='optimizer':p['native_control']['optimizer_executed']=True
    elif damage=='credit_short':p['limits']['max_credits']=404
    elif damage=='credit_pair':p['pair_budget']['max_credits']=630
    elif damage=='native_zero':p['limits']['max_native_operations']=0
    elif damage=='new_alias':p['native_control']['old_pair_leg']='baseline'
    with pytest.raises(ValueError):enroll.validate_profile(p)
