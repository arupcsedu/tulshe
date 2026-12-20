"""Prospective campaign wiring and current-design controls, entirely inert."""
from copy import deepcopy
from types import ModuleType,SimpleNamespace
import sys
import pytest

from . import model_lab_campaign_results as results,model_lab_endpoint_protocol as ep
from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
from . import model_lab_metrics as metrics,model_lab_campaign_assessments as reviews
from .db import digest
from .test_model_lab_campaign_results import fixture,final_fixture
from .test_model_lab_power_registration import record,assessment
from .test_model_lab_perceived_power import upgraded_fixture
from tools.test_ltx_perceived_cohort_proposal import statistical_document


def perceived(monkeypatch,control=False):
 f=fixture(monkeypatch,control=control)
 selected={'schema_version':ep.SELECTION,'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':'9'*64}
 f.metric['content'].update(schema_version=ep.PERCEIVED_CERT,primary_endpoint=ep.PERCEIVED,
  statistical_protocol_sha256='9'*64,method_id='synthetic-perceived-primary',
  qualification={'qualified':True,'scope':'perceived-camera-adherence','blockers':[]},
  endpoint_methods={ep.PERCEIVED:'synthetic-perceived-primary','prompt_adherence':'synthetic-prompt','temporal_stability':'synthetic-temporal'})
 f.metric['content_sha256']=digest(f.metric['content'])
 f.settings['content'].update(endpoint_protocol=selected,statistical_protocol_sha256='9'*64)
 f.settings['content_sha256']=digest(f.settings['content'])
 f.payload['metric_reference']['digest']=f.metric['content_sha256'];f.payload['settings_reference']['digest']=f.settings['content_sha256']
 f.report.update(schema_version=ep.REPORT,endpoint_protocol=selected)
 for case in f.report['cases']:case['endpoints']['primary']['method_id']='synthetic-perceived-primary'
 # The metric validator's new named definition is owned by the scoring agent;
 # preserve its actual value/binding checks while providing that definition in
 # this isolated checkout. No method certificate is issued by this fixture.
 monkeypatch.setitem(metrics.BY_ID,ep.PERCEIVED,{'id':ep.PERCEIVED,'unit':'score','requires_qualified_method':True})
 monkeypatch.setattr(metrics,'SCORE_IDS',metrics.SCORE_IDS|{ep.PERCEIVED})
 f.selected=selected
 return f


@pytest.mark.parametrize('control',[False,True])
def test_new_report_emits_named_measurements_and_explicit_v2_source_units(monkeypatch,control):
 f=perceived(monkeypatch,control);value=results.measurement_report(f.conn,f.row,f.payload,{})
 assert value['endpoint_protocol']==f.selected and value['statistical_protocol_sha256']=='9'*64
 assert all(u['schema_version']==(ep.CONTROL_UNIT if control else ep.UNIT)for u in value['_unit_documents'])
 assert all(u['endpoint_protocol']==f.selected for u in value['_unit_documents'])
 assert {u['metric_id']for u in value['_unit_documents']}=={ep.PERCEIVED,'prompt_adherence','temporal_consistency'}
 assert all(u['metric_id']!='camera_compliance'for u in value['_unit_documents'])
 assert not any(q.startswith(('INSERT','UPDATE'))for q,_ in f.conn.calls)


@pytest.mark.parametrize('damage',['legacyreport','noselection','wrongselection','oldsettings','oldmethod','oldcertificate'])
def test_old_primary_records_and_unbound_new_declarations_never_mix(monkeypatch,damage):
 f=perceived(monkeypatch)
 if damage=='legacyreport':f.report['schema_version']='ltx-campaign-paired-measurements-v1'
 elif damage=='noselection':f.report.pop('endpoint_protocol')
 elif damage=='wrongselection':f.report['endpoint_protocol']=dict(f.selected,statistical_protocol_sha256='f'*64)
 elif damage=='oldsettings':f.settings['content'].pop('endpoint_protocol')
 elif damage=='oldmethod':f.report['cases'][0]['endpoints']['primary']['method_id']='synthetic-primary'
 elif damage=='oldcertificate':
  f.metric['content'].update(schema_version='old',primary_endpoint=ep.PHYSICAL,
   qualification={'qualified':True,'scope':'primary-camera-command','blockers':[]})
 with pytest.raises(ValueError):results.measurement_report(f.conn,f.row,f.payload,{})


def final_perceived(monkeypatch,margin):
 f=final_fixture(monkeypatch);protocol=statistical_document()
 for e in results.ENDPOINTS:
  protocol['endpoint_designs'][e]['margin']=margin if e=='primary'else .58 if e=='blinded_preference'else -.03
  protocol['endpoint_designs'][e]['expected_mean']=max(protocol['endpoint_designs'][e]['expected_mean'],
   protocol['endpoint_designs'][e]['margin']+.01)
 f.design.update(schema_version=ep.POWER_REQUEST,endpoint_protocol={'schema_version':ep.SELECTION,
  'primary_endpoint':ep.PERCEIVED,'statistical_protocol_sha256':digest(protocol)},_canonical_statistical_protocol=protocol)
 return f


def test_final_named_endpoint_uses_new_approved_margins_and_binds_result_digest(monkeypatch):
 f=final_perceived(monkeypatch,.03);value=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert value['outcome']=='improved' and value['endpoint_gates']['primary']
 assert value['endpoint_protocol']==f.design['endpoint_protocol']
 assert value['endpoint_thresholds']['primary']==.03
 assert value['endpoint_thresholds']['blinded_preference']==.58
 assert value['thresholds_source']=='approved_perceived_statistical_protocol'
 assert not value['release_qualified']


def test_approved_new_margin_cannot_fall_back_to_old_five_percent(monkeypatch):
 f=final_perceived(monkeypatch,.20);value=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert not value['endpoint_gates']['primary'] and value['outcome']=='no_gain'
 assert not value['quality_qualified']
 assert value['endpoint_thresholds']['primary']==.20


def test_equal_numeric_results_carry_distinct_statistical_exception_bindings(monkeypatch):
 f=final_perceived(monkeypatch,.03);a=results.final_evaluation(f.conn,f.row,f.payload,{})
 f.design['_canonical_statistical_protocol']['endpoint_designs']['primary']['margin']=.04
 f.design['endpoint_protocol']['statistical_protocol_sha256']=digest(f.design['_canonical_statistical_protocol'])
 b=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert a['base_evaluation_digest']!=b['base_evaluation_digest']
 assert a['evaluation_digest']!=b['evaluation_digest']


def canonical_design(tmp_path,monkeypatch):
 # Restore real typed-record and human-review predicates after the fixture's
 # explicitly unrelated producer seams; all row data remain in-memory.
 typed=power._typed_ref;humans=power._assessments
 conn,row,authority,request,proof,records=upgraded_fixture(tmp_path,monkeypatch)
 monkeypatch.setattr(power,'_typed_ref',typed);monkeypatch.setattr(power,'_assessments',humans)
 statistic=deepcopy(records['statistical_design_review']['content'])
 statistic.update(dataset_digest='b'*64,assessment_ids=['s0','s1','s2'])
 sr=record(conn,row,'statistical','statistical_design_review',statistic)
 request['canonical_references']['statistical_design_review']={'evidence_id':sr['id'],'digest':sr['content_sha256']}
 for i in range(3):assessment(conn,row,'s'+str(i),kind='statistical_design',binding=power._scope(request))
 selected=request['endpoint_protocol'];protocol=statistical_document()
 records['metric_qualification']['content']['statistical_protocol']=deepcopy(protocol)
 records['metric_qualification']['content_sha256']=digest(records['metric_qualification']['content'])
 request['canonical_references']['qualified_metric_receipt']['digest']=records['metric_qualification']['content_sha256']
 pr=record(conn,row,'power','power_design',{'status':'verified','dataset_digest':'b'*64,'request_sha256':proof(request),
  'endpoint_protocol':selected,'statistical_protocol_sha256':selected['statistical_protocol_sha256'],'statistical_protocol':protocol})
 matrix={'endpoint_protocol':selected,'statistical_protocol_sha256':selected['statistical_protocol_sha256'],
  'scientific_dependencies':{'metric_qualification':records['metric_qualification']['content_sha256'],'power_design':pr['content_sha256']}}
 calls=[]
 monkeypatch.setattr(results,'_current_perceived_certificate',lambda *_:calls.append('current-issued-certificate-seam'))
 return SimpleNamespace(conn=conn,row=row,authority=authority,request=request,records=records,power=pr,matrix=matrix,
  statistic=sr,issuer_calls=calls,check=lambda:results.canonical_perceived_design(conn,row,records['metric_qualification'],
   records['inference_settings'],matrix,pr,authority))


def test_current_typed_statistical_design_remains_verifiable_after_legitimate_heldout_exposure(tmp_path,monkeypatch):
 f=canonical_design(tmp_path,monkeypatch);f.conn.exposures=[{'source_group_id':'scn09800'}]
 request,protocol=f.check()
 assert protocol['primary_endpoint']==ep.PERCEIVED
 assert request['endpoint_protocol']==f.request['endpoint_protocol']
 assert f.issuer_calls
 assert not any('model_lab_final_cohorts'in q or'model_lab_heldout_exposures'in q for q,_ in f.conn.calls)


@pytest.mark.parametrize('damage',['revokedhuman','wrongsourceauthority','oldstatisticalscope','wrongrawdesign','matrixselection','metricreference'])
def test_old_or_revoked_design_cannot_supply_new_final_thresholds(tmp_path,monkeypatch,damage):
 f=canonical_design(tmp_path,monkeypatch)
 if damage=='revokedhuman':f.conn.assessments['s0']['deleted_at']='revoked'
 elif damage=='wrongsourceauthority':f.statistic['authority_sha256']='f'*64
 elif damage=='oldstatisticalscope':
  f.statistic['content']['scope_digest']='f'*64;f.statistic['content_sha256']=digest(f.statistic['content'])
 elif damage=='wrongrawdesign':
  f.power['content']['statistical_protocol']['endpoint_designs']['primary']['margin']=.001
  f.power['content_sha256']=digest(f.power['content']);f.matrix['scientific_dependencies']['power_design']=f.power['content_sha256']
 elif damage=='matrixselection':f.matrix['endpoint_protocol']=dict(f.matrix['endpoint_protocol'],statistical_protocol_sha256='f'*64)
 elif damage=='metricreference':f.records['metric_qualification']['id']='not-original-metric'
 with pytest.raises(ValueError):f.check()


def test_study_review_target_precedes_certificate_and_power_request(monkeypatch):
 row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 proposal={'schema_version':'ltx-perceived-camera-statistical-proposal-v1','dataset_digest':'a'*64,
  'primary_endpoint':ep.PERCEIVED,'qualification_study_policy':{'synthetic':'validated-by-owned-qualifier-seam'}}
 monkeypatch.setattr(reviews.core,'_operator_campaign',lambda *_:row)
 monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
 monkeypatch.setattr(evidence,'_proof',lambda *_:deepcopy(proposal))
 observed=[];module=ModuleType('services.api.model_lab_perceived_qualification')
 def validate(_conn,campaign,document,issuer=None,authority=None):
  assert campaign==row and document==proposal and issuer is None
  observed.append(deepcopy(document));return digest(document)
 module.validate_study_proposal=validate
 monkeypatch.setitem(sys.modules,module.__name__,module)
 monkeypatch.setattr(power,'_bound_request',lambda *_:pytest.fail('Prospective study target required funded power/certificate'))
 inserts=[]
 class Conn:
  def execute(self,query,params):
   if query.startswith('SELECT'):return SimpleNamespace(fetchone=lambda:None)
   assert query.startswith('INSERT INTO model_lab_campaign_review_targets');inserts.append(params)
   return SimpleNamespace(fetchone=lambda:None)
 value=reviews.prepare_design_target(Conn(),'campaign',workspace_id='workspace',operator_id='operator',
  kind='statistical_design',document_sha256='b'*64,authority={'synthetic':'private-proof-seam'})
 assert value['target_digest']==digest(proposal) and len(observed)==len(inserts)==1
 scope=inserts[0][5].obj
 assert scope['review_document']==proposal
