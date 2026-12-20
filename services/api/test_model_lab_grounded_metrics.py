"""Annotation-assisted proof projection format only; no certificate/real data."""
from copy import deepcopy

import pytest

from . import model_lab_metrics as metrics
from ml.ltx_lab.grounded_scoring import METHOD


def observation(metric,endpoint):
    method=METHOD+':'+endpoint
    cfg={'baseline_version_id':'synthetic-base','evaluation':{'samples':[{'id':'synthetic-sample','seed':42,'prompt_digest':'a'*64}],
        'cohort_digest':'b'*64,'settings_digest':'c'*64,'qualified_methods':{metric:method}}}
    row={'sample_id':'synthetic-sample','variant':'baseline','metric_id':metric,'value':.5,'status':'measured',
        'reason':'Synthetic format boundary, never generated-domain qualification','cohort_digest':'b'*64,'prompt_digest':'a'*64,
        'seed':42,'settings_digest':'c'*64,'version_id':'synthetic-base','method_id':method,'qualified':True,
        'raw':{'grounded_execution_proof_sha256':'d'*64}}
    return cfg,row


@pytest.mark.parametrize('metric,endpoint',[('camera_compliance','primary'),('prompt_adherence','prompt_adherence'),
    ('temporal_consistency','temporal_stability')])
def test_known_annotation_assisted_projection_preserves_only_exact_hash(metric,endpoint):
    cfg,row=observation(metric,endpoint)
    assert metrics.validate(row,cfg,None)==row


@pytest.mark.parametrize('damage',['path','wrong_method','wrong_endpoint','arbitrary_string','wrong_metric'])
def test_hash_projection_cannot_smuggle_paths_or_claim_another_method(damage):
    cfg,row=observation('camera_compliance','primary')
    if damage=='path':row['raw']['grounded_execution_proof_sha256']='/private/reviewer-record'
    if damage=='wrong_method':row['method_id']='some-other-method';cfg['evaluation']['qualified_methods']['camera_compliance']=row['method_id']
    if damage=='wrong_endpoint':row['method_id']=METHOD+':prompt_adherence';cfg['evaluation']['qualified_methods']['camera_compliance']=row['method_id']
    if damage=='arbitrary_string':row['raw']['private_profile_path']='/private/secret-profile'
    if damage=='wrong_metric':row['metric_id']='latency_seconds'
    with pytest.raises(ValueError,match='MEASUREMENT_RAW'):metrics.validate(row,cfg,None)


def test_paired_report_preserves_verified_hash_projection_and_primary_unit_method(monkeypatch):
    from . import model_lab_campaign_results as results,model_lab_grounded_qualification as grounded
    from .test_model_lab_campaign_results import fixture
    from .db import digest
    f=fixture(monkeypatch);content=f.metric['content']
    content.update(method_id=METHOD+':primary',execution_mode='annotation_assisted',
        endpoint_methods={e:METHOD+':'+e for e in ['primary','prompt_adherence','temporal_stability']})
    f.metric['content_sha256']=digest(content)
    for case in f.report['cases']:
        for endpoint,values in case['endpoints'].items():
            values['method_id']=content['endpoint_methods'][endpoint]
            values['raw']={'grounded_execution_proof_sha256':'d'*64}
    calls=[]
    # Separate external/native authentication is an explicitly labelled seam;
    # actual report projection/metric validation/unit construction remain real.
    def authenticate(conn,row,report,metric,authority):calls.append(report)
    monkeypatch.setattr(grounded,'validate_measurement_report',authenticate)
    value=results.measurement_report(f.conn,f.row,f.payload,{})
    assert calls and len(value['_measurement_documents'])==12
    assert all(d['measurement']['raw']=={'grounded_execution_proof_sha256':'d'*64} for d in value['_measurement_documents'])
    assert all(u['method_id']==content['method_id'] for u in value['_unit_documents'] if u['endpoint']=='primary')
    def missing_evidence(*_):raise ValueError('SYNTHETIC_MISSING_ACTUAL_EXECUTION')
    monkeypatch.setattr(grounded,'validate_measurement_report',missing_evidence)
    with pytest.raises(ValueError,match='MISSING_ACTUAL_EXECUTION'):results.measurement_report(f.conn,f.row,f.payload,{})
