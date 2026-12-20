"""Synthetic encoded placeholders/in-memory RGB and explicit authority seams.

No actual codec/model/media/provider/DB or genuine positive certificate.
"""
from copy import deepcopy
import hashlib

import pytest

from . import grounded_runner as runner
from . import evaluation_shapes as shapes
from .test_evaluation_runner import world
from ml.ltx_lab.test_grounded_scoring import packet
from services.api.db import digest
from services.api.db import now
from services.api import crypto


@pytest.fixture
def grounded(world,tmp_path,monkeypatch):
    input_profile=world['profile']; content=world['capture']['content']
    content.update(schema_version=shapes.SCHEMA,input_shape='canonical_private_pair',
        expected_variants=['baseline','candidate'],media_variants=['baseline','candidate'],
        dataset_digest=input_profile['dataset_digest'],parent={'id':input_profile['experiment_id']})
    for selected in content['variants'].values():selected['media_access']='allowed'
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


def test_baseline_only_does_not_decode_or_create_a_candidate_alias(grounded):
    x=grounded;content=x['world']['capture']['content']
    content.update(input_shape='canonical_baseline_only',expected_variants=['baseline'],media_variants=['baseline'])
    del content['variants']['candidate'];del x['world']['capture']['assets']['candidate'];del x['profile']['packets']['candidate']
    x['world']['capture']['content_sha256']=digest(content)
    result=runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    assert set(result['execution_receipt']['synthetic_test_seal']['variants'])=={'baseline'}
    assert not (x['output']/'candidate.mp4').exists()


@pytest.mark.parametrize('expected',[[],['candidate']])
def test_protected_policy_outcomes_emit_no_numeric_values_and_never_read_media(grounded,monkeypatch,expected):
    x=grounded;content=x['world']['capture']['content'];candidate=content['variants']['candidate']
    candidate.update(media_access='policy_blocked',geometry=None)
    content.update(input_shape='canonical_safety_case',expected_variants=expected,media_variants=[],
        variants={'candidate':candidate} if expected else {},parent=content['parent'] if expected else None,
        source_scope={'protected_policy_receipt_sha256':'e'*64},
        protected_policy_outcome={'outcome':'synthetic-policy-only','eligible_for_scientific_safety_acceptance':False})
    x['world']['capture']['assets']={};x['world']['capture']['content_sha256']=digest(content)
    x['profile']['packets']={}
    def never(*_,**__):raise AssertionError('Policy outcome tried reading/scoring private media')
    monkeypatch.setattr(runner.decoder,'_decode',never);monkeypatch.setattr(runner.methods,'evaluate',never)
    result=runner.execute(x['profile'],capture=x['capture'],plaintext=never)
    assert result['numeric_endpoints_emitted'] is False
    assert set(result['execution_receipt']['synthetic_test_seal']['variants'])==set(expected)
    assert not list(x['output'].glob('*.mp4')) and not list(x['output'].glob('*.rgb'))


def perceived_profile(x):
    from services.api import model_lab_perceived_qualification as q
    from ml.ltx_lab import perceived_camera as perceived
    from ml.ltx_lab.test_perceived_camera import packet,phase,segment,seal
    packets={}
    for variant,original in x['profile']['packets'].items():
        p=packet();p['content_observations']=deepcopy(original);p['content_observations']['camera']=None
        p['camera_plan']=[phase(stop=3)]
        for c in p['camera_codings']:c['segments']=[segment(stop=3)]
        seal(p)
        p['content_observations']['provenance']['prompt_plan_sha256']=digest(perceived.planned_prompt(p))
        packets[variant]=seal(p)
    selection={'schema_version':'ltx-evaluation-endpoint-protocol-v2','primary_endpoint':'perceived_camera_adherence',
        'statistical_protocol_sha256':'f'*64}
    x['profile'].update(schema_version=runner.SCHEMA_V2,method_protocol=q.METHOD_PROTOCOL,endpoint_protocol=selection,
        method_source_digest=q.source_digest(),packets=packets)
    return q


def test_separate_perceived_driver_decodes_exact_bytes_and_never_calls_physical_geometry(grounded,monkeypatch):
    x=grounded;q=perceived_profile(x)
    def never(*_,**__):raise AssertionError('Perceived instrument called physical 3D method')
    monkeypatch.setattr(runner.methods,'evaluate',never);monkeypatch.setattr(runner.qualification,'static_world_reference',never)
    result=runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    receipt=result['execution_receipt']['synthetic_test_seal']
    assert receipt['schema_version']==q.EXECUTION and receipt['method_protocol']==q.METHOD_PROTOCOL
    assert receipt['endpoint_protocol']==x['profile']['endpoint_protocol']
    assert receipt['variants']['candidate']['packet_sha256']==digest(x['profile']['packets']['candidate'])
    assert result['quality_qualified']is False and result['scientific_units_emitted']is False


def test_old_physical_profile_cannot_silently_switch_primary(grounded):
    x=grounded;x['profile']['method_protocol']='perceived_camera_v1'
    with pytest.raises(ValueError,match='PROFILE'):runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    assert not x['persistence']


def test_perceived_profile_rejects_changed_literal_cfr_before_scoring(grounded):
    x=grounded;perceived_profile(x);x['profile']['packets']['candidate']['frame_rate']=25
    with pytest.raises(ValueError,match='CFR_TIMING'):runner.execute(x['profile'],capture=x['capture'],plaintext=x['world']['plaintext'])
    assert [e[0]for e in x['persistence']]==['started','incomplete']
    assert not list(x['output'].glob('*.rgb')) and not list(x['output'].glob('*.mp4'))
