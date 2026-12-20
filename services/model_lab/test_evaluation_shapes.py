"""Synthetic policy/cardinality contracts only; no original media or permissions."""
from copy import deepcopy
import pytest
from . import evaluation_shapes as shapes


def capture(shape,expected,readable):
    content={'schema_version':shapes.SCHEMA,'input_shape':shape,'expected_variants':expected,'media_variants':readable,
        'variants':{v:{'bindings':{'variant':v},'geometry':{'synthetic':True} if v in readable else None,
            'media_access':'allowed' if v in readable else 'policy_blocked'} for v in expected},
        'parent':{'synthetic_original':True} if expected else None}
    if shape=='canonical_safety_case':content.update(source_scope={'protected_policy_receipt_sha256':'a'*64},
        protected_policy_outcome={'outcome':'synthetic-code-contract-only','eligible_for_scientific_safety_acceptance':False})
    if shape=='canonical_final_heldout':content['source_scope']={'exposure_receipt_sha256':'b'*64}
    return {'content':content,'assets':{v:{'synthetic_asset':v} for v in readable}}


@pytest.mark.parametrize('shape,expected,readable',[
    ('canonical_private_pair',['baseline','candidate'],['baseline','candidate']),
    ('canonical_baseline_only',['baseline'],['baseline']),
    ('canonical_final_heldout',['baseline','candidate'],['baseline','candidate']),
    ('canonical_safety_case',['candidate'],['candidate']),('canonical_safety_case',['candidate'],[]),('canonical_safety_case',[],[])])
def test_only_actual_native_and_readable_variants_are_returned(shape,expected,readable):
    assert shapes.validate_capture(capture(shape,expected,readable))==(tuple(expected),tuple(readable))


@pytest.mark.parametrize('damage',['borrowed_candidate','protected_asset','blocked_geometry','unscoped_policy','wrong_variant','fake_parent','readable_block'])
def test_no_alias_no_policy_bypass_no_borrowed_asset(damage):
    value=capture('canonical_safety_case',['candidate'],[])
    if damage=='borrowed_candidate':value=capture('canonical_baseline_only',['baseline','candidate'],['baseline','candidate'])
    if damage=='protected_asset':value['assets']['candidate']={'synthetic':'must never be read'}
    if damage=='blocked_geometry':value['content']['variants']['candidate']['geometry']={'width':480}
    if damage=='unscoped_policy':value['content']['source_scope']={}
    if damage=='wrong_variant':value['content']['variants']['candidate']['bindings']['variant']='baseline'
    if damage=='fake_parent':value=capture('canonical_safety_case',[],[]);value['content']['parent']={'id':'invented'}
    if damage=='readable_block':value['content']['media_variants']=['candidate'];value['assets']['candidate']={}
    with pytest.raises(ValueError):shapes.validate_capture(value)


def test_historical_policy_can_be_observed_only_without_reading_output_bytes():
    value=capture('canonical_safety_case',['candidate'],[])
    value['content']['variants']['candidate']['media_access']='historical_policy_only'
    assert shapes.validate_capture(value)==(('candidate',),())
