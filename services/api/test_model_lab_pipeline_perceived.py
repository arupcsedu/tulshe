"""Pure metadata report controls; these synthetic records cannot enter a registrar."""
from copy import deepcopy
import pytest

from . import model_lab_pipeline as pipeline,model_lab_endpoint_protocol as endpoints
from .test_model_lab_pipeline import snapshot,record
from tools.test_ltx_perceived_cohort_proposal import statistical_document


def bound():
    state=snapshot();protocol=statistical_document();selection={'schema_version':endpoints.SELECTION,
        'primary_endpoint':endpoints.PERCEIVED,'statistical_protocol_sha256':'d'*64}
    reference=lambda row:{'evidence_id':row['id'],'digest':row['content_sha256']}
    fields={'endpoint_protocol':selection,'statistical_protocol_sha256':'d'*64}
    metric=record(state,'metric_qualification',{'schema_version':endpoints.PERCEIVED_CERT,
        'primary_endpoint':endpoints.PERCEIVED,'statistical_protocol_sha256':'d'*64,
        'qualification':{'qualified':True,'scope':'perceived-camera-adherence','blockers':[]}})
    settings=record(state,'inference_settings',fields)
    review=record(state,'statistical_design_review',{**fields,'scope_digest':'e'*64,'statistical_protocol':protocol})
    power=record(state,'power_design',{**fields,'scope_digest':'e'*64,'statistical_protocol':protocol,
        'canonical_refs':{'qualified_metric_receipt':reference(metric),'inference_settings_record':reference(settings),
                          'statistical_design_review':reference(review)}})
    matrix=record(state,'matrix_freeze',{**fields,'scientific_dependencies':{'metric_qualification':metric['content_sha256'],
        'power_design':power['content_sha256']},'inference_settings':reference(settings)})
    value={**fields,'endpoint_thresholds':{k:s['margin']for k,s in protocol['endpoint_designs'].items()},
           'thresholds_source':'approved_perceived_statistical_protocol'}
    return state,matrix,value,power,review,settings


def test_perceived_report_uses_exact_current_typed_protocol_not_physical_default():
    state,matrix,value,*_=bound()
    assert pipeline.final_thresholds(state,matrix,value)['primary']==.07
    assert pipeline.final_thresholds(state,matrix,value)['blinded_preference']==.54


def test_ambiguous_current_metric_inventory_cannot_hide_bound_new_endpoint():
    state,matrix,*_=bound()
    record(state,'metric_qualification',{'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]}})
    assert state.one('metric_qualification') is None
    matrix['content'].pop('endpoint_protocol')
    with pytest.raises(ValueError):
        pipeline.final_thresholds(state,matrix,{})


@pytest.mark.parametrize('change',['caller_margin','missing_selection','stale_power','changed_review','wrong_settings','stat_hash','false_margin','legacy_relabel'])
def test_final_metadata_rejects_unbound_or_relabelled_thresholds(change):
    state,matrix,value,power,review,settings=bound()
    if change=='caller_margin':value['endpoint_thresholds']['primary']=.01
    elif change=='missing_selection':value.pop('endpoint_protocol')
    elif change=='stale_power':matrix['content']['scientific_dependencies']['power_design']='f'*64
    elif change=='changed_review':review['content']['statistical_protocol']=deepcopy(review['content']['statistical_protocol']);review['content']['statistical_protocol']['endpoint_designs']['primary']['margin']=.02
    elif change=='wrong_settings':power['content']['canonical_refs']['inference_settings_record']['digest']='f'*64
    elif change=='stat_hash':value['statistical_protocol_sha256']='f'*64
    elif change=='false_margin':value['endpoint_thresholds']['primary']=False
    elif change=='legacy_relabel':metric=state.one('metric_qualification');metric['content']['qualification']['scope']='primary-camera-command'
    with pytest.raises((ValueError,KeyError,StopIteration)):
        pipeline.final_thresholds(state,matrix,value)
