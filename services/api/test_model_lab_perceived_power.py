"""Inert SQL seams: prospective semantic selection cannot reuse physical proof."""
from copy import deepcopy
from pathlib import Path
import pytest

from . import model_lab_power_registration as power,model_lab_endpoint_protocol as ep
from .db import digest
from .test_model_lab_power_registration import prepared_validation_fixture
from tools import ltx_cohort_proposal as planner
from tools.test_ltx_perceived_cohort_proposal import statistical_document


def upgraded_fixture(tmp_path,monkeypatch):
    conn,row,authority,request,proof,records=prepared_validation_fixture(tmp_path,monkeypatch)
    row['_dataset_digest']='b'*64
    rawdoc=statistical_document();pin=proof(rawdoc)
    selected={'schema_version':ep.SELECTION,'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':pin}
    request.update(schema_version=ep.POWER_REQUEST,endpoint_protocol=selected,
        statistical_protocol={'path':str(Path(authority['proof_root'])/(pin+'.json')),'sha256':pin})
    metric=records['metric_qualification'];metric['content'].update(schema_version=ep.PERCEIVED_CERT,
        primary_endpoint=ep.PERCEIVED,statistical_protocol_sha256=pin,
        qualification={'qualified':True,'scope':'perceived-camera-adherence','blockers':[]},
        method_id='synthetic-perceived-phase-method',endpoint_methods={ep.PERCEIVED:'synthetic-perceived-phase-method',
            'prompt_adherence':'synthetic-content-method','temporal_stability':'synthetic-temporal-method'})
    metric['content_sha256']=digest(metric['content'])
    settings=records['inference_settings'];settings['content'].update(endpoint_protocol=selected,
        statistical_protocol_sha256=pin);settings['content_sha256']=digest(settings['content'])
    for key,rec in [('qualified_metric_receipt',metric),('inference_settings_record',settings)]:
        request['canonical_references'][key]['digest']=rec['content_sha256']
    from . import model_lab_campaign_evidence as evidence
    doc=evidence._proof(authority,request['observations']['sha256'])
    doc.update(schema_version=ep.OBSERVATIONS,endpoint_protocol=selected,
        qualified_metric_receipt_digest=metric['content_sha256'],inference_settings_record_digest=settings['content_sha256'])
    byold={}
    for old,record in list(conn.units.items()):
        unit=record['content'];unit.update(schema_version=ep.UNIT,endpoint_protocol=selected,
            metric_id=ep.PERCEIVED,method_id='synthetic-perceived-phase-method',
            qualified_metric_receipt_digest=metric['content_sha256'])
        new=digest(unit);record['content_sha256']=new;byold[old]=new
        conn.units.pop(old);conn.units[new]=record
    for o in doc['rows']:o['unit_evidence_sha256']=byold[o['unit_evidence_sha256']]
    for key,record in list(conn.measurements.items()):
        record['measurement'].update(metric_id=ep.PERCEIVED,method_id='synthetic-perceived-phase-method')
        record['measurement_sha256']=digest(record['measurement'])
        conn.measurements.pop(key);conn.measurements[(*key[:-1],ep.PERCEIVED)]=record
    source=conn.records['units'];source['content'].update(endpoint_protocol=selected,
        unit_digests=sorted(conn.units));source['content_sha256']=digest(source['content'])
    docpin=proof(doc);request['observations']={'path':str(Path(authority['proof_root'])/(docpin+'.json')),'sha256':docpin}
    records['statistical_design_review']['content'].update(scope_digest=power._scope(request),
        endpoint_protocol=selected,statistical_protocol_sha256=pin,statistical_protocol=rawdoc)
    return conn,row,authority,request,proof,records


def test_new_canonical_units_compute_perceived_variance_and_keep_other_missing_endpoints(tmp_path,monkeypatch):
    conn,row,authority,request,proof,_=upgraded_fixture(tmp_path,monkeypatch)
    result=power.recompute_proposal(conn,row,proof(request),authority)
    assert result['endpoint_protocol']==request['endpoint_protocol']
    assert result['primary_metric_id']==ep.PERCEIVED
    assert result['endpoints'][0]['complete_scene_groups']==2
    assert result['endpoints'][0]['measured_scene_sample_variance']==pytest.approx(.0002)
    assert result['endpoints'][0]['expected_mean_design_assumption']==.23
    assert result['endpoints'][0]['required_central95_lower_bound_exceeds']==.07
    assert not result['freeze_allowed'] and not result['quality_qualified']


def test_new_actual_registration_reaches_missing_cohort_fence_not_false_ready(tmp_path,monkeypatch):
    conn,row,authority,request,proof,_=upgraded_fixture(tmp_path,monkeypatch)
    checksum=proof(request);result=power.recompute_proposal(conn,row,checksum,authority)
    with pytest.raises(ValueError,match='SCENE_COUNTS_NOT_POWERED'):
        power.validate_power(conn,row,{'request_sha256':checksum,'proposal_sha256':proof(result)},authority)


def test_new_scope_separates_all_old_human_budget_operational_design_approvals(tmp_path,monkeypatch):
    conn,row,authority,request,proof,_=upgraded_fixture(tmp_path,monkeypatch)
    selected=power._scope(request);old=deepcopy(request);old['schema_version']='ltx-cohort-freeze-request-v1'
    old.pop('endpoint_protocol');old.pop('statistical_protocol')
    assert selected!=power._scope(old)
    altered=deepcopy(request);altered['endpoint_protocol']['statistical_protocol_sha256']='f'*64
    altered['statistical_protocol']['sha256']='f'*64
    assert power._scope(altered)!=selected


@pytest.mark.parametrize('target,mutation',[
    ('metric',lambda v:v.update(schema_version='ltx-old-metric-qualification',primary_endpoint='camera_compliance',
        qualification={'qualified':True,'scope':'primary-camera-command','blockers':[]})),
    ('metric',lambda v:v.update(statistical_protocol_sha256='f'*64)),
    ('metric',lambda v:v.update(qualification={'qualified':False,'scope':'perceived-camera-adherence','blockers':[]})),
    ('settings',lambda v:v.pop('endpoint_protocol')),
    ('settings',lambda v:v.update(statistical_protocol_sha256='f'*64)),
])
def test_new_unit_resolver_rejects_old_or_unqualified_certificates_and_settings(tmp_path,monkeypatch,target,mutation):
    conn,row,_,request,_,records=upgraded_fixture(tmp_path,monkeypatch)
    metric=records['metric_qualification'];settings=records['inference_settings']
    mutation((metric if target=='metric'else settings)['content'])
    with pytest.raises(ValueError):power._unit_resolver(conn,row,request,metric,settings)


@pytest.mark.parametrize('mutation,code',[
    (lambda u:u.update(schema_version=power.UNIT_SCHEMA),'CANONICAL_UNIT_SCOPE'),
    (lambda u:u.pop('endpoint_protocol'),'CANONICAL_UNIT_SCOPE'),
    (lambda u:u.update(metric_id='camera_compliance'),'ENDPOINT_METHOD_REQUIRED'),
    (lambda u:u.update(method_id='old-physical-method'),'ENDPOINT_METHOD_NOT_QUALIFIED'),
    (lambda u:u.update(metric_id='human_consensus'),'PRIMARY_QUALIFIED_METHOD_REQUIRED'),
])
def test_new_unit_never_aliases_physical_human_or_other_method(tmp_path,monkeypatch,mutation,code):
    conn,row,_,request,_,records=upgraded_fixture(tmp_path,monkeypatch)
    old,nextrecord=next(iter(conn.units.items()));unit=nextrecord['content'];mutation(unit)
    checksum=digest(unit);conn.units[checksum]=nextrecord;conn.units.pop(old)
    conn.records['units']['content']['unit_digests'].append(checksum)
    conn.records['units']['content_sha256']=digest(conn.records['units']['content'])
    scope={k:unit[k]for k in ['sample_id','group_id','seed','endpoint','training_manifest_digest',
        'official_evaluation_manifest_digest','inference_settings_digest','qualified_metric_receipt_digest']}
    resolver=power._unit_resolver(conn,row,request,records['metric_qualification'],records['inference_settings'])
    with pytest.raises(ValueError,match=code):resolver(checksum,**scope)


def test_source_receipt_cannot_remain_old_v1_while_units_claim_new_endpoint(tmp_path,monkeypatch):
    conn,row,_,request,_,records=upgraded_fixture(tmp_path,monkeypatch)
    record=conn.records['units'];record['content'].pop('endpoint_protocol');record['content_sha256']=digest(record['content'])
    checksum,record=next(iter(conn.units.items()));unit=record['content']
    scope={k:unit[k]for k in ['sample_id','group_id','seed','endpoint','training_manifest_digest',
        'official_evaluation_manifest_digest','inference_settings_digest','qualified_metric_receipt_digest']}
    resolver=power._unit_resolver(conn,row,request,records['metric_qualification'],records['inference_settings'])
    with pytest.raises(ValueError,match='SOURCE_ENDPOINT_PROTOCOL'):resolver(checksum,**scope)


@pytest.mark.parametrize('mutation,code',[
    (lambda r:r.pop('endpoint_protocol'),'PROSPECTIVE_ENDPOINT_PROTOCOL'),
    (lambda r:r.update(statistical_protocol_sha256='f'*64),'PROSPECTIVE_ENDPOINT_PROTOCOL'),
    (lambda r:r['statistical_protocol']['endpoint_designs']['primary'].update(margin=.05),'ORIGINAL_APPROVED_STATISTICAL_PROTOCOL'),
    (lambda r:r.update(scope_digest='f'*64),'INDEPENDENT_STATISTICAL_DESIGN'),
])
def test_independent_statistical_review_must_cover_original_new_protocol(tmp_path,monkeypatch,mutation,code):
    conn,row,authority,request,proof,records=upgraded_fixture(tmp_path,monkeypatch)
    mutation(records['statistical_design_review']['content'])
    with pytest.raises(ValueError,match=code):power.validate_power(conn,row,
        {'request_sha256':proof(request),'proposal_sha256':proof({'synthetic':'not ready'})},authority)


def test_statistical_path_comes_only_from_original_content_addressed_authority(tmp_path,monkeypatch):
    conn,row,authority,request,proof,_=upgraded_fixture(tmp_path,monkeypatch)
    request['statistical_protocol']['path']=str(tmp_path/'unapproved-statistical-protocol.json')
    with pytest.raises(ValueError,match='CONTENT_ADDRESSED_INPUT'):
        power.recompute_proposal(conn,row,proof(request),authority)
