"""Synthetic encoded placeholders/in-memory RGB and explicit authority seams.

No actual codec/model/media/provider/DB or genuine positive certificate.
"""
from copy import deepcopy
import hashlib

import pytest

from . import grounded_runner as runner
from .test_evaluation_runner import world
from ml.ltx_lab.test_grounded_scoring import packet
from services.api.db import digest
from services.api.db import now
from services.api import crypto


@pytest.fixture
def grounded(world,tmp_path,monkeypatch):
    input_profile=world['profile']; content=world['capture']['content']
    content.update(dataset_digest=input_profile['dataset_digest'],parent={'id':input_profile['experiment_id']})
    world['capture']['content_sha256']=digest(content)
    packets={}
    for variant,selected in content['variants'].items():
        raw=tmp_path/(variant+'-expected-synthetic.rgb')
        decoded=world['decode'](input_profile,world['sources'][variant],raw,selected['geometry'],0)
        hashes=[hashlib.sha256(bytes([level])*(32*32*3)).hexdigest() for level in [0,30,60]]
        value=packet(3); value['geometry'].update(width=32,height=32)
        value['binding'].update({k:v for k,v in selected['bindings'].items() if k!='config_sha256'})
        value['binding'].update(campaign_id=input_profile['campaign_id'],group_id='sample_control',
            dataset_sha256=input_profile['dataset_digest'],decode_receipt_sha256=digest(decoded),pts_sha256=digest(decoded['timestamps_seconds']))
        value['timestamps']=decoded['timestamps_seconds'];value['frame_hashes']=hashes
        value['provenance']['observation_source_sha256']=digest({'decode':decoded,'frame_hashes':hashes})
        value['provenance']['prompt_plan_sha256']=runner.planned_prompt(value)
        packets[variant]=value
    runtime={'synthetic-boundary':'actual version/native pins tested separately'}
    monkeypatch.setattr(runner,'runtime_pins',lambda:deepcopy(runtime))
    # This seam is deliberately NOT a cryptographic/genuine execution assertion.
    monkeypatch.setattr(crypto,'seal_json',lambda value,context:{'synthetic_test_seal':value,'context':context})
    persistence=[]
    def begin(row,intent):
        persistence.append(('started',deepcopy(intent)))
        return {'id':'synthetic-execution','intent_sha256':digest(intent),'created_at':now()}
    def finish(row,original,*,receipt=None,error_class=None):
        assert persistence and persistence[0][0]=='started'
        assert not (output/'execution.json').exists(),'File export preceded committed synthetic DB boundary'
        persistence.append(('completed' if receipt else 'incomplete',deepcopy(receipt) if receipt else error_class))
    output=world['output']/input_profile['action_id']
    monkeypatch.setattr(runner.qualification,'begin_execution',begin)
    monkeypatch.setattr(runner.qualification,'finish_execution',finish)
    profile={'schema_version':runner.SCHEMA,'input_profile':input_profile,'method_source_digest':runner.qualification.source_digest(),
        'runtime':runtime,'purpose':'qualification','preregistration_id':'synthetic-prereg','metric_reference':None,'packets':packets}
    row={'id':input_profile['campaign_id'],'workspace_id':input_profile['workspace_id'],'head_epoch':1}
    def capture(initial=None): return deepcopy(world['capture']),deepcopy(row),None
    return {'profile':profile,'world':world,'capture':capture,'output':output,'persistence':persistence}


def test_annotation_acquisition_exports_original_bindings_without_inventing_labels(grounded):
    x=grounded;x['profile'].update(purpose='acquisition',packets={})
    result=runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    inputs=result['annotation_inputs']
    assert inputs['variants']['baseline']['binding']['artifact_sha256']==x['world']['capture']['content']['variants']['baseline']['bindings']['artifact_sha256']
    assert len(inputs['variants']['candidate']['frame_hashes'])==3
    assert result['quality_qualified'] is False and result['scientific_units_emitted'] is False
    assert [e[0] for e in x['persistence']]==['started','completed']
    assert not list(x['output'].glob('*.rgb')) and not list(x['output'].glob('*.mp4'))


def test_actual_recomputed_annotations_bind_exact_frames_and_cleanup_but_emit_no_science(grounded):
    x=grounded; result=runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    receipt=result['execution_receipt']['synthetic_test_seal']
    assert receipt['purpose']=='qualification' and receipt['preregistration_id']=='synthetic-prereg'
    assert receipt['variants']['baseline']['packet_sha256']==digest(x['profile']['packets']['baseline'])
    assert result['scientific_units_emitted'] is False and result['quality_qualified'] is False
    assert [e[0] for e in x['persistence']]==['started','completed']
    assert not list(x['output'].glob('*.rgb')) and not list(x['output'].glob('*.mp4'))


@pytest.mark.parametrize('damage',['frame','pts','artifact','decode','prompt_plan','source'])
def test_original_artifact_decode_pts_frame_and_prompt_plan_tampering_is_not_scored(grounded,damage):
    x=grounded; value=x['profile']['packets']['candidate']
    if damage=='frame':value['frame_hashes'][1]='0'*64
    if damage=='pts':value['timestamps'][1]+=.001;value['binding']['pts_sha256']=digest(value['timestamps'])
    if damage=='artifact':value['binding']['artifact_sha256']='0'*64
    if damage=='decode':value['binding']['decode_receipt_sha256']='0'*64
    if damage=='prompt_plan':value['constraints'][0]['subject']='different-object'
    if damage=='source':value['provenance']['observation_source_sha256']='0'*64
    with pytest.raises(ValueError): runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    assert (x['output']/'failure.json').is_file() and not (x['output']/'execution.json').exists()
    assert [e[0] for e in x['persistence']]==['started','incomplete']
    assert not list(x['output'].glob('*.mp4')) and not list(x['output'].glob('*.rgb'))


def test_original_namespace_cannot_be_replayed_as_a_second_execution(grounded):
    x=grounded;runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    with pytest.raises(ValueError,match='FRESH_DEDICATED'): runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
