"""Closed input-shape admission before any scientific preparation or spend."""
from copy import deepcopy
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from . import model_lab_grounded_qualification as q,model_lab_campaign_evidence as evidence,model_lab_campaigns as flow
from .db import digest


def certificate():
    return {'execution_mode':'annotation_assisted','supported_input_shapes':['canonical_private_pair']}


def test_pair_certificate_allows_only_its_actual_executable_shape():
    q.require_input_shapes(certificate(),['canonical_private_pair'])
    for shape in ['canonical_baseline_only','canonical_safety_case','canonical_final_heldout']:
        with pytest.raises(ValueError,match='SCIENTIFIC_INPUT_SHAPE_NOT_SUPPORTED'):q.require_input_shapes(certificate(),[shape])
    with pytest.raises(ValueError,match='SUPPORTED_INPUT_SHAPES_REQUIRED'):
        q.require_input_shapes({'execution_mode':'annotation_assisted'},['canonical_private_pair'])


def test_matrix_freeze_rejects_paired_only_before_sources_serving_or_spend(monkeypatch):
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    content={'dataset_digest':'a'*64,**certificate()};checksum=digest(content)
    record={**row,'kind':'metric_qualification','content':content,'content_sha256':checksum}
    fields={'comparisons','execution_envelope','campaign_budget','cohort_digest','scientific_dependencies','matrix_digest',
        'inference_settings','validation_cohort','serving_runtime','pair_budget','final_protocol'}
    payload={key:None for key in fields}
    payload['comparisons']=[{'id':'B-minimal-text','techniques':['T0'],'native_config':None}]
    payload['scientific_dependencies']={'metric_qualification':checksum,'power_design':'b'*64,'rights':'c'*64}
    monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
    monkeypatch.setattr(flow,'_source_reviews',lambda *_:pytest.fail('Sources/preparation reached before shape rejection'))
    class MetadataOnly:
        calls=0
        def execute(self,sql,params):
            self.calls+=1;assert sql.startswith('SELECT') and params==(row['id'],checksum)
            return SimpleNamespace(fetchone=lambda:record)
    conn=MetadataOnly()
    with pytest.raises(ValueError,match='SCIENTIFIC_INPUT_SHAPE_NOT_SUPPORTED'):
        evidence._validate(conn,row,'matrix_freeze',payload,{})
    assert conn.calls==1


def test_scientific_admission_rechecks_old_matrix_before_any_new_work(monkeypatch):
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'bound_packet_entry':{'packet_digest':'p'*64}}
    content={'dataset_digest':'a'*64,**certificate()};checksum=digest(content)
    record={'kind':'metric_qualification','head_epoch':1,'authority_sha256':'d'*64,'content':content}
    matrix={'content':{'dataset_digest':'a'*64,'cohort_digest':'b'*64,
        'scientific_dependencies':{'metric_qualification':checksum,'power_design':'e'*64,'rights':'f'*64}}}
    monkeypatch.setattr(flow.core,'require_current',lambda *_a,**_kw:None)
    monkeypatch.setattr(flow,'_source_reviews',lambda *_:{'approve':3,'reject':0,'needs_correction':0,'review_ids':['synthetic-review']})
    monkeypatch.setattr(evidence,'_authority',lambda:({},'d'*64))
    class MetadataOnly:
        def execute(self,sql,params):
            assert sql.startswith('SELECT')
            if 'FROM model_lab_final_cohorts' in sql:return SimpleNamespace(fetchone=lambda:{'head_epoch':1,'dataset_manifest_digest':'a'*64,
                'cohort_digest':'b'*64,'group_records':[{'synthetic':'no heldout data'}]})
            assert params==(row['id'],checksum)
            return SimpleNamespace(fetchone=lambda:record)
    with pytest.raises(HTTPException) as error:flow.scientific_scope(MetadataOnly(),row,matrix=matrix,lock=False)
    assert error.value.status_code==409 and error.value.detail['code']=='model_lab_metric_input_shape_unsupported'
