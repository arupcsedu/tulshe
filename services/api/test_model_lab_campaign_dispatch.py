"""CPU-only synthetic dispatcher-envelope checks; no admission or GPU calls."""
from copy import deepcopy
import pytest
from fastapi import HTTPException
from . import model_lab_campaigns as campaigns


def fixture():
    image='sha256:'+'a'*64
    runtime={'runtime_image_digest':image,'executor_digest':'b'*64,'engine_digest':'c'*64}
    dispatch={'image':{'image_digest':image},'value':{'device':0,'executor_digest':'b'*64,'engine_digest':'c'*64,
        'max_steps':2000,'max_wall_seconds':7200,'max_output_bytes':8*1024**3,'max_snapshot_bytes':1024**2,
        'max_pipeline_wall_seconds':600}}
    matrix={'full_training_input_snapshot_bytes':1024,'execution_envelope':{'max_wall_seconds':300,'max_pipeline_wall_seconds':600},
        'comparisons':[{'native_config':{'physical_device':0,'steps':4,'max_wall_seconds':300,'max_output_bytes':1024**2}}]}
    return dispatch,matrix,runtime


def test_new_pipeline_profile_matches_exact_explicit_frozen_envelope():
    dispatch,matrix,runtime=fixture()
    assert campaigns.validate_dispatch(dispatch,matrix,runtime,0)is True


@pytest.mark.parametrize('damage',['profile_cap','matrix_cap','below_executor','boolean','wrong_device','runtime_source'])
def test_pipeline_envelope_or_source_changes_cannot_silently_raise_admission_caps(damage):
    dispatch,matrix,runtime=fixture()
    if damage=='profile_cap':dispatch['value']['max_pipeline_wall_seconds']=1200
    elif damage=='matrix_cap':matrix['execution_envelope']['max_pipeline_wall_seconds']=18000
    elif damage=='below_executor':matrix['execution_envelope']['max_pipeline_wall_seconds']=299
    elif damage=='boolean':matrix['execution_envelope']['max_pipeline_wall_seconds']=True
    elif damage=='wrong_device':dispatch['value']['device']=4
    elif damage=='runtime_source':runtime['executor_digest']='0'*64
    with pytest.raises((ValueError,HTTPException)):campaigns.validate_dispatch(dispatch,matrix,runtime,0)


def test_legacy_matrix_envelope_defaults_to_executor_cap_without_extra_pipeline_time():
    dispatch,matrix,runtime=fixture()
    del matrix['execution_envelope']['max_pipeline_wall_seconds']
    with pytest.raises(HTTPException):campaigns.validate_dispatch(dispatch,matrix,runtime,0)
    dispatch['value']['max_pipeline_wall_seconds']=300
    assert campaigns.validate_dispatch(dispatch,matrix,runtime,0)is True
