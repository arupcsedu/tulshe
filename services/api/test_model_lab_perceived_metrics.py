"""Projection checks only: no real methods/people/qualifications are admitted."""
import pytest
from . import model_lab_metrics as metrics
from .test_model_lab_grounded_metrics import observation
from ml.ltx_lab.perceived_camera import METHOD


@pytest.mark.parametrize('metric,endpoint',[('perceived_camera_adherence','perceived_camera_adherence'),
    ('prompt_adherence','prompt_adherence'),('temporal_consistency','temporal_stability')])
def test_named_perceived_projection_preserves_exact_original_proof_hash(metric,endpoint):
    cfg,row=observation(metric,endpoint);row.update(method_id=METHOD+':'+endpoint,raw={'perceived_execution_proof_sha256':'d'*64})
    cfg['evaluation']['qualified_methods'][metric]=row['method_id']
    assert metrics.validate(row,cfg,None)==row


@pytest.mark.parametrize('damage',['physical_alias','physical_method','path','integer','semantic_alias'])
def test_perceived_proof_cannot_relabel_physics_or_carry_private_paths(damage):
    cfg,row=observation('perceived_camera_adherence','perceived_camera_adherence')
    row.update(method_id=METHOD+':perceived_camera_adherence',raw={'perceived_execution_proof_sha256':'d'*64})
    if damage=='physical_alias':row['metric_id']='camera_compliance'
    if damage=='physical_method':row['method_id']='ltx-grounded-annotations-v1:primary'
    if damage=='path':row['raw']['perceived_execution_proof_sha256']='/private/annotation'
    if damage=='integer':row['raw']['perceived_execution_proof_sha256']=int('1'*64)
    if damage=='semantic_alias':row['method_id']=METHOD+':prompt_adherence'
    cfg['evaluation']['qualified_methods'][row['metric_id']]=row['method_id']
    with pytest.raises(ValueError,match='MEASUREMENT_RAW'):metrics.validate(row,cfg,None)
