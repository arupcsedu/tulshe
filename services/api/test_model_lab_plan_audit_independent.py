"""Independent request-only plan validation: no issuer, DB or media operations."""
from copy import deepcopy
import hashlib
import pytest

from services.api import model_lab_perceived_plans as plans,model_lab_endpoint_protocol as ep
from services.api.db import digest
from ml.ltx_lab import perceived_camera as methods


def request():
    prompt='Original synthetic character moves across a plaza under a clear view.'
    pin=hashlib.sha256(prompt.encode()).hexdigest()
    parent={'id':'synthetic-parent','config':{'production':{'prompt':prompt,'prompt_digest':pin,
        'settings_digest':'e'*64,'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42}},
        'dataset':{'digest':'a'*64}}}
    parent['config_sha256']=digest(parent['config'])
    phase={'id':'phase1','start':0,'stop':120,'effects':['apparent_pan_left'],
        'reference_frame':'viewer_upright','subject_id':None}
    atom={'id':'exists','kind':'exists','subject':'id:hero','target':None,'value':None,'start':0,'stop':120}
    material={'schema_version':plans.SCHEMA+'-original-material','experiment_id':parent['id'],
        'experiment_config_sha256':parent['config_sha256'],'native_prompt':prompt,
        'request_plans':{v:{'schema_version':methods.SCHEMA+'-prompt-plan','prompt_sha256':pin,
            'camera_plan':[deepcopy(phase)],'content_constraints':[deepcopy(atom)]}for v in ['baseline','candidate']}}
    certificate={'schema_version':ep.PERCEIVED_CERT,'primary_endpoint':ep.PERCEIVED,
        'statistical_protocol_sha256':'b'*64,'supported_input_shapes':['canonical_private_pair'],'supported_settings':['e'*64],
        'qualification':{'scope':'perceived-camera-adherence','qualified':True,'blockers':[]}}
    return parent,material,{'content':certificate,'content_sha256':digest(certificate)}


def test_valid_request_only_material_can_bind_before_outputs_exist(monkeypatch):
    parent,material,metric=request()
    monkeypatch.setattr(plans.q,'source_digest',lambda:'e'*64)
    result=plans._binding({'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1},
        parent,metric,{'issuer_id':'synthetic-issuer','dataset_digest':'a'*64},material)
    assert result['request_plan_sha256']=={v:digest(p)for v,p in material['request_plans'].items()}
    assert 'artifact_sha256'not in result and 'canonical_inputs_sha256'not in result


@pytest.mark.parametrize('damage',['nullphase','unknown_effect','opposing_effects','untyped_actor'])
def test_prework_custody_rejects_request_plans_that_cannot_ever_match_a_valid_instrument_packet(monkeypatch,damage):
    parent,material,metric=request();plan=material['request_plans']['baseline']
    if damage=='nullphase':plan['camera_plan']=[None]
    elif damage=='unknown_effect':plan['camera_plan'][0]['effects']=['physical_world_orbit_unsupported']
    elif damage=='opposing_effects':plan['camera_plan'][0]['effects']=['apparent_pan_left','apparent_pan_right']
    else:plan['content_constraints'][0]['subject']='hero'
    monkeypatch.setattr(plans.q,'source_digest',lambda:'e'*64)
    with pytest.raises(ValueError):
        plans._binding({'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1},
            parent,metric,{'issuer_id':'synthetic-issuer','dataset_digest':'a'*64},material)
