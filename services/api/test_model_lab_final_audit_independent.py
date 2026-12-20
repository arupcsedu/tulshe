"""Independent metadata/purpose controls; no live authority or operations."""
from copy import deepcopy
import pytest

from services.api import model_lab_pipeline as pipeline,model_lab_endpoint_protocol as ep
from services.api.db import digest
from services.api.test_model_lab_pipeline import record
from services.api.test_model_lab_pipeline_perceived import bound
from tools import ltx_cohort_proposal as planner
from tools.test_ltx_perceived_cohort_proposal import statistical_document


def test_legacy_metadata_branch_rejects_the_actually_bound_perceived_certificate_among_multiple_metrics():
    state,matrix,*_=bound()
    # Multiple current certificates are legal inventory. The matrix's exact
    # dependency still selects the perceived certificate, even when one() is
    # deliberately unavailable because more than one certificate is present.
    record(state,'metric_qualification',{'schema_version':'synthetic-physical-certificate',
        'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]}})
    assert state.one('metric_qualification') is None
    matrix['content'].pop('endpoint_protocol');matrix['content'].pop('statistical_protocol_sha256')
    matrix['content_sha256']=digest(matrix['content'])
    with pytest.raises((ValueError,KeyError,StopIteration)):
        pipeline.final_thresholds(state,matrix,{})


@pytest.mark.parametrize('endpoint,margin',[
    ('primary',-.000001),('blinded_preference',.499999),
    ('prompt_adherence',-.050001),('temporal_stability',-.050001),('visual_quality',-.050001)])
def test_raw_statistical_design_cannot_approve_worse_than_required_release_floors(endpoint,margin):
    doc=statistical_document();doc['endpoint_designs'][endpoint]['margin']=margin
    with pytest.raises(ValueError,match='RELEASE_MARGIN_FLOOR'):
        planner.validate_statistical_protocol(doc)


@pytest.mark.parametrize('endpoint,margin',[
    ('primary',0.),('blinded_preference',.5),('prompt_adherence',-.05),
    ('temporal_stability',-.05),('visual_quality',-.05)])
def test_release_floor_is_not_silently_substituted_for_supplied_stricter_design(endpoint,margin):
    doc=statistical_document();doc['endpoint_designs'][endpoint]['margin']=margin
    original=deepcopy(doc)
    assert planner.validate_statistical_protocol(doc)==original
