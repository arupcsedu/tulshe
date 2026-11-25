"""Closed broker framing grammar: caller expressions remain disallowed."""
import copy
import pytest
from services.asset_processing.recipes import RecipeError,arguments_from_plan,plan_from_arguments


def arguments(crop):
    return ['-i','/inputs/f0.png','-vf',crop,'-c:v','libx264','/work/output.mp4']


@pytest.mark.parametrize('x,y',[(0,0),(500,500),(1000,1000),(1,999),(1000,0)])
def test_canonical_framing_roundtrip(x,y):
    args=arguments(f'crop=256:320:2*floor((iw-ow)*{x}/2000):2*floor((ih-oh)*{y}/2000)')
    plan=plan_from_arguments(args,args[-1])
    assert arguments_from_plan(plan)==args


def test_legacy_center_recipe_roundtrip_unchanged():
    args=arguments('crop=320:256')
    assert arguments_from_plan(plan_from_arguments(args,args[-1]))==args


@pytest.mark.parametrize('crop',[
    'crop=256:320:2*floor((iw-ow)*1001/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*0/2000):2*floor((ih-oh)*1001/2000)',
    'crop=256:320:2*floor((iw-ow)*-1/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*0500/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*500.0/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*true/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*500/1000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:2*ceil((iw-ow)*500/2000):2*floor((ih-oh)*0/2000)',
    'crop=256:320:(iw-ow)/2:(ih-oh)/2',
    'crop=256:320:0:0',
    'crop=256:320:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*0/2000)+1',
    'crop=256:320:2*floor((ih-oh)*500/2000):2*floor((iw-ow)*0/2000)',
    'crop=256:320:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*0/2000):exact=1',
    'movie=/etc/passwd',
])
def test_noncanonical_or_unbounded_expressions_rejected(crop):
    args=arguments(crop)
    with pytest.raises(RecipeError):plan_from_arguments(args,args[-1])


def test_direct_broker_plan_cannot_bypass_anchor_bound():
    args=arguments('crop=256:320:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*0/2000)')
    plan=copy.deepcopy(plan_from_arguments(args,args[-1]))
    plan['steps'][1]['filters'][0]['parameters']=plan['steps'][1]['filters'][0]['parameters'].replace('*500/','*9999/')
    with pytest.raises(RecipeError):arguments_from_plan(plan)
