"""Explicit synthetic canonical fixtures: never live scientific approvals."""
from copy import deepcopy
from types import SimpleNamespace
import math
import statistics

import pytest

from . import model_lab_campaign_results as results
from .db import digest
from .test_model_lab_power_registration import SyntheticConnection,Result,record


class Connection(SyntheticConnection):
 def __init__(self):super().__init__();self.configs={};self.targets={};self.pairs=[];self.agent_calls=[]
 def execute(self,sql,params):
  if 'pg_advisory_xact_lock' in sql:return Result([])
  if 'FROM model_lab_experiments' in sql:return Result([{'config':self.configs[params[0]]}])
  if 'FROM model_lab_campaign_review_targets' in sql:return Result([self.targets[params[0]]]if params[0]in self.targets else[])
  if 'FROM model_lab_campaign_agent_calls' in sql:return Result(self.agent_calls)
  if 'FROM model_lab_campaign_pairs' in sql:return Result(self.pairs)
  if "kind='operating_cost_measurements'" in sql:return Result([record for record in self.records.values()if record['kind']=='operating_cost_measurements'])
  if 'FROM model_lab_scientific_records' in sql and 'content_sha256=%s' in sql:return Result([record for record in self.records.values()if record['content_sha256']==params[1]])
  if 'FROM model_lab_campaign_attempts' in sql:return Result([self.attempts[params[0]]]if params[0]in self.attempts else[])
  if 'FROM model_lab_campaign_runs' in sql:return Result([self.runs[params[0]]]if params[0]in self.runs else[])
  if 'SELECT id FROM model_lab_campaign_assessments' in sql:
   return Result([{'id':value['id']}for value in self.assessments.values()if value['kind']==params[2]and value['evidence_digest']==params[3]])
  return super().execute(sql,params)


def fixture(monkeypatch,*,control=False):
 from . import model_lab_campaign_evidence as evidence
 from .model_lab_power_registration import _case_settings
 conn=Connection();row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 settings=record(conn,row,'settings','inference_settings',{'settings':{'parameters':{'seed':42}},
  'settings_digest':digest({'parameters':{'seed':42}}),'generation_seeds':[42,43]})
 metric=record(conn,row,'metric','metric_qualification',{'dataset_digest':'a'*64,'source_sha256':'b'*64,
  'method_id':'synthetic-primary','endpoint_methods':{'prompt_adherence':'synthetic-prompt','temporal_stability':'synthetic-temporal'},
  'qualification':{'qualified':True,'scope':'primary-camera-command','blockers':[]},'supported_evaluation_manifests':['c'*64]})
 method=metric['content'];parents={};children={};cases=[]
 for i in range(2):
  sample=f'scn{9600+i:05d}-cam00';parent=f'parent-{i}';seed=43;setting=_case_settings(settings,seed)
  parents[parent]={'id':parent,'campaign_id':row['id'],'head_epoch':1,'state':'completed','all_agent_jobs_completed':True,
   'pair_digest':digest({'pair':i}),'settings_digest':setting,
   'campaign_scope':{'sample_id':sample,'seed':seed,'control_kind':'base-only'if control else'adapter-pair','comparison_id':'B-minimal-text'if control else'S00'}}
  cfg={'evaluation':{'samples':[{'id':sample,'seed':seed,'prompt_digest':'d'*64}],
   'settings_digest':setting,'cohort_digest':'e'*64},'baseline_version_id':'base','dataset':{'digest':'a'*64}}
  conn.configs[parent]=cfg
  for variant in(['baseline']if control else['baseline','candidate']):
   ident=parent+'-'+variant;children[ident]={'id':ident,'experiment_id':parent,'variant':variant,'pair_digest':parents[parent]['pair_digest'],
    'settings_digest':setting,'output_sha256':digest({'artifact':ident}),'adapter_sha256':'f'*64 if variant=='candidate'else None}
  cases.append({'experiment_id':parent,'source_sample_id':sample,'group_id':sample.split('-')[0],'seed':seed,
   'official_evaluation_manifest_digest':'c'*64,'baseline_job_id':parent+'-baseline',
   'candidate_job_id':None if control else parent+'-candidate','endpoints':{
    endpoint:{'baseline':.4,'method_id':method['method_id']if endpoint=='primary'else method['endpoint_methods'][endpoint],
     'raw':{},**({}if control else{'candidate':.6+.01*i})}for endpoint in['primary','prompt_adherence','temporal_stability']}})
 report={'schema_version':'ltx-campaign-paired-measurements-v1','campaign_id':row['id'],'head_epoch':1,
  'dataset_digest':'a'*64,'method_source_sha256':'b'*64,'cases':cases}
 monkeypatch.setattr(evidence,'_ref',lambda _c,_r,reference,**_k:conn.records[reference['evidence_id']])
 monkeypatch.setattr(evidence,'_proof',lambda *_:deepcopy(report))
 monkeypatch.setattr(results,'_child',lambda _c,_r,ident:children[ident])
 monkeypatch.setattr(results,'_parent',lambda _c,_r,ident:parents[ident])
 payload={'report_sha256':'1'*64,'metric_reference':{'evidence_id':'metric','digest':metric['content_sha256']},
  'settings_reference':{'evidence_id':'settings','digest':settings['content_sha256']}}
 return SimpleNamespace(conn=conn,row=row,settings=settings,metric=metric,parents=parents,children=children,report=report,payload=payload)


def test_paired_report_produces_exact_units_and_atomic_registrar_documents(monkeypatch):
 f=fixture(monkeypatch);value=results.measurement_report(f.conn,f.row,f.payload,{})
 assert len(value['_unit_documents'])==6 and len(value['_measurement_documents'])==12
 assert value['evaluation_split']=='validation'
 assert all(unit['candidate']>unit['baseline']for unit in value['_unit_documents'])
 assert all(doc['measurement_sha256']==digest(doc['measurement'])for doc in value['_measurement_documents'])
 assert not any(sql.startswith(('INSERT','UPDATE'))for sql,_ in f.conn.calls)


def test_baseline_control_reports_are_not_adapter_gains(monkeypatch):
 f=fixture(monkeypatch,control=True);value=results.measurement_report(f.conn,f.row,f.payload,{})
 assert len(value['_measurement_documents'])==6
 assert all(unit['schema_version']=='ltx-canonical-baseline-control-unit-v1'
  and unit['candidate']is None and unit['candidate_job_id']is None for unit in value['_unit_documents'])


@pytest.mark.parametrize('damage',['unqualified','method_source','old_head','wrong_group','duplicate_case','wrong_method','nan','bool_score','out_of_range','other_parent','wrong_seed'])
def test_signed_report_never_substitutes_for_current_method_and_original_bindings(monkeypatch,damage):
 f=fixture(monkeypatch);case=f.report['cases'][0]
 if damage=='unqualified':f.metric['content']['qualification']['qualified']=False
 elif damage=='method_source':f.report['method_source_sha256']='0'*64
 elif damage=='old_head':f.report['head_epoch']=0
 elif damage=='wrong_group':case['group_id']='scn09999'
 elif damage=='duplicate_case':f.report['cases'].append(deepcopy(case))
 elif damage=='wrong_method':case['endpoints']['primary']['method_id']='unqualified-metric'
 elif damage=='nan':case['endpoints']['primary']['candidate']=float('nan')
 elif damage=='bool_score':case['endpoints']['primary']['candidate']=True
 elif damage=='out_of_range':case['endpoints']['primary']['candidate']=1.01
 elif damage=='other_parent':f.children[case['candidate_job_id']]['experiment_id']='other-parent'
 elif damage=='wrong_seed':case['seed']=42
 with pytest.raises((ValueError,KeyError)):results.measurement_report(f.conn,f.row,f.payload,{})


@pytest.mark.parametrize('bad',[[True,.1],[float('nan'),.2],[float('inf'),.1]])
def test_scene_interval_rejects_unmeasured_or_nonfinite_values(bad):
 with pytest.raises(ValueError):results.paired_interval(bad)


def test_conditional_scene_interval_counts_scenes_and_has_no_singleton_ci():
 assert results.paired_interval([.1])is None
 a,b=results.paired_interval([.1,.2])
 assert (a+b)/2==pytest.approx(.15)and b-.15==pytest.approx(12.707*.05)
 assert results.paired_interval([.2,.2])==[.2,.2]


def test_no_release_report_cannot_close_an_improved_result(monkeypatch):
 from . import model_lab_campaign_evidence as evidence
 final={'dataset_digest':'a'*64,'matrix_digest':'b'*64,'outcome':'no_gain','all_release_gates_passed':False,
  'candidate_digest':'c'*64,'evaluation_digest':'d'*64}
 monkeypatch.setattr(evidence,'_ref',lambda *_a,**_k:{'content':final})
 report={'final_evaluation_digest':'d'*64,'candidate_digest':'c'*64,'summary':'The measured independent held-out evidence does not support release.','publication':'no_release'}
 monkeypatch.setattr(evidence,'_proof',lambda *_:report)
 result=results.no_release_report(None,{}, {'final_evaluation':{},'report_sha256':'e'*64},{})
 assert result['published']is result['release_qualified']is False
 final.update(outcome='improved',all_release_gates_passed=True)
 with pytest.raises(ValueError):results.no_release_report(None,{}, {'final_evaluation':{},'report_sha256':'e'*64},{})


def test_no_release_report_is_bound_to_original_candidate_and_evaluation(monkeypatch):
 from . import model_lab_campaign_evidence as evidence
 final={'outcome':'inconclusive','all_release_gates_passed':False,'evaluation_digest':'a'*64,'candidate_digest':'b'*64}
 monkeypatch.setattr(evidence,'_ref',lambda *_a,**_k:{'content':final})
 monkeypatch.setattr(evidence,'_proof',lambda *_:{'final_evaluation_digest':'a'*64,'candidate_digest':'c'*64,'summary':'No release due to insufficient authentic evidence.','publication':'no_release'})
 with pytest.raises(ValueError,match='REPORT_BINDING'):
  results.no_release_report(None,{}, {'final_evaluation':{},'report_sha256':'e'*64},{})


def comparison_fixture(monkeypatch,*,control=False):
 from . import model_lab_power_registration as power
 from .test_model_lab_campaign_assessments import blind_target
 from .test_model_lab_power_registration import assessment
 from services.model_lab import campaign_native
 f=fixture(monkeypatch,control=control)
 generated=results.measurement_report(f.conn,f.row,f.payload,{})
 documents=list(generated['_unit_documents']);assignments={}
 for doc in generated['_measurement_documents']:
  value=doc['measurement'];key=(doc['experiment_id'],value['sample_id'],value['variant'],value['metric_id'])
  f.conn.measurements[key]={'measurement':value,'measurement_sha256':digest(value)}
 if not control:
  for case in f.report['cases']:
   for endpoint in ['visual_quality','blinded_preference']:
    base=next(deepcopy(doc)for doc in documents if doc['sample_id']==case['source_sample_id'])
    for key in ['baseline','candidate','status','human_assessment_ids']:base.pop(key)
    base.update(endpoint=endpoint,metric_id='human_consensus',method_id='human_consensus_v1')
    original=digest(base);assignment={'order':['baseline','candidate'],'nonce':'1'*64}
    base['blinding_digest']=digest({'scope_sha256':original,**assignment});binding=digest(base);ids=[]
    for i in range(3):
     ident=case['experiment_id']+'-'+endpoint+'-'+str(i);ids.append(ident)
     value=assessment(f.conn,f.row,ident,kind=endpoint,binding=binding,
      scores={'baseline':.4,'candidate':.8})
     value['content']['blinding_digest']=base['blinding_digest'];value['content_sha256']=digest(value['content'])
    assignments[binding]=base['blinding_digest']
    documents.append({**base,'baseline':.5 if endpoint=='blinded_preference'else statistics.fmean([.4]*3),
     'candidate':1. if endpoint=='blinded_preference'else statistics.fmean([.8]*3),'status':'measured','human_assessment_ids':ids})
 source=record(f.conn,f.row,'unit-source','validation_measurements',{'dataset_digest':'a'*64,
  'evaluation_split':'validation','unit_digests':sorted(digest(value)for value in documents),'blind_assignments':assignments})
 for value in documents:
  checksum=digest(value);f.conn.units[checksum]={'content':value,'content_sha256':checksum,'head_epoch':1,'source_receipt_id':source['id']}
 schedule=[{'sample_id':case['source_sample_id'],'seed':case['seed'],'variant':variant}for case in f.report['cases']
  for variant in(['baseline']if control else['baseline','candidate'])]
 binding={'recipe_digest':'2'*64,'native_config':None if control else{'synthetic_native_config':True},'inference_schedule':schedule}
 run={'id':'run','campaign_id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator',
  'config':{'dataset_digest':'a'*64,'matrix_digest':'3'*64,'agent_capability_id':'synthetic-agent'}}
 run['config_sha256']=digest(run['config']);f.conn.runs['run']=run
 attempt={'id':'attempt','run_id':'run','campaign_id':'campaign','status':'awaiting_evaluation','comparison_id':'B-minimal-text'if control else'S00',
  'config':binding,'config_sha256':digest(binding),'native_action_id':None if control else'native'}
 f.conn.attempts['attempt']=attempt
 for i,parent in enumerate(f.parents.values()):
  pair={'pair_digest':parent['pair_digest'],'adapter_sha256':'f'*64,'settings_digest':parent['settings_digest']}
  f.conn.pairs.append({'sample_id':f.report['cases'][i]['source_sample_id'],'seed':43,'experiment_id':parent['id'],
   'pair':pair,'pair_sha256':digest(pair)})
 roles=['master','data_developer','training_developer','evaluation_developer','master','data_verifier','training_verifier','evaluation_verifier','master']
 for i,role in enumerate(roles):
  decision={'role':role,'verdict':'accept'}
  f.conn.agent_calls.append({'job_id':'agent-'+str(i),'role':role,'slot':'slot-'+str(i),'round':0,'state':'completed','workspace_id':'workspace','user_id':'operator',
   'decision':decision,'decision_sha256':digest(decision),'payload':{'internal_purpose':'model_lab_campaign','capability_id':'synthetic-agent',
    'model_lab_campaign_context':{'run_id':'run','attempt_id':'attempt','config_sha256':run['config_sha256'],'role':role,'slot':'slot-'+str(i),'round':0}}})
 f.conn.dispatches['native']={'status':'completed','receipt':{'synthetic':'retained-host-return'},'receipt_sha256':digest({'synthetic':'retained-host-return'})}
 monkeypatch.setattr(campaign_native,'verify_host_receipt',lambda *_:{'adapter_sha256':'f'*64})
 monkeypatch.setattr(results,'_protocol',lambda *_:(f.metric,f.settings))
 monkeypatch.setattr(power,'_child',lambda _c,_r,ident:f.children[ident])
 f.attempt=attempt;f.run=run;f.documents=documents;f.payload={'attempt_id':'attempt','unit_digests':sorted(f.conn.units)}
 return f


def test_technique_result_rechecks_real_units_roles_and_independent_scene_means(monkeypatch):
 f=comparison_fixture(monkeypatch);result=results.comparison_result(f.conn,f.row,f.payload)
 assert result['primary_gain']==pytest.approx(.205)and result['independent_scene_groups']==2
 assert result['outcome']=='positive'and result['candidate_digest']=='f'*64
 assert result['quality_qualified']is result['release_qualified']is False
 assert result['_attempt_completion']=={'attempt_id':'attempt','run_id':'run'}
 public={key:value for key,value in result.items()if not key.startswith('_')}
 source=record(f.conn,f.row,'result','technique_result',{'status':'verified',**public})
 f.attempt['status']='completed';f.attempt['receipt_id']=source['id']
 assert results.verify_comparison_record(f.conn,f.row,source)==public
 with pytest.raises(ValueError,match='ORIGINAL_COMPARISON_NOT_EXECUTED'):
  results.comparison_result(f.conn,f.row,f.payload)


def test_T0_baseline_only_finalizer_has_no_training_or_adapter_gain(monkeypatch):
 f=comparison_fixture(monkeypatch,control=True);result=results.comparison_result(f.conn,f.row,f.payload)
 assert result['baseline_control_completed']is result['no_optimizer_executed']is True
 assert result['primary_gain']is result['primary_ci95']is result['candidate_digest']is None
 assert result['outcome']=='positive'and result['quality_qualified']is False


@pytest.mark.parametrize('damage',['missing_endpoint','other_workspace_agent','duplicate_agent','model_objection','wrong_adapter',
 'edited_source','wrong_seed','unknown_score','test_leakage','wrong_pair'])
def test_comparison_completion_cannot_be_asserted_by_agents_or_unrelated_units(monkeypatch,damage):
 f=comparison_fixture(monkeypatch)
 if damage=='missing_endpoint':f.payload['unit_digests'].pop()
 elif damage=='other_workspace_agent':f.conn.agent_calls[0]['workspace_id']='other'
 elif damage=='duplicate_agent':f.conn.agent_calls[1]['job_id']=f.conn.agent_calls[0]['job_id']
 elif damage=='model_objection':
  f.conn.agent_calls[-1]['decision']['verdict']='block';f.conn.agent_calls[-1]['decision_sha256']=digest(f.conn.agent_calls[-1]['decision'])
 elif damage=='wrong_adapter':
  f.conn.pairs[0]['pair']['adapter_sha256']='0'*64;f.conn.pairs[0]['pair_sha256']=digest(f.conn.pairs[0]['pair'])
 elif damage=='edited_source':f.conn.records['unit-source']['content']['unit_digests']=[];f.conn.records['unit-source']['content_sha256']=digest(f.conn.records['unit-source']['content'])
 elif damage=='wrong_pair':f.children['parent-0-candidate']['experiment_id']='parent-1'
 else:
  checksum=f.payload['unit_digests'][0];unit=f.conn.units[checksum]['content']
  if damage=='wrong_seed':unit['seed']=42
  elif damage=='unknown_score':unit['status']='unavailable'
  elif damage=='test_leakage':unit['evaluation_split']='test'
 with pytest.raises((ValueError,KeyError)):results.comparison_result(f.conn,f.row,f.payload)


def test_human_producer_preserves_negative_scores_and_three_reviewers_are_not_scene_N(monkeypatch):
 from .test_model_lab_campaign_assessments import blind_target
 from .test_model_lab_power_registration import assessment
 conn=Connection();row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 target=blind_target();conn.targets['target']=target
 for i in range(3):
  actual=assessment(conn,row,'human-'+str(i),kind='visual_quality',binding=target['target_digest'],scores={'baseline':.8,'candidate':.1})
  actual['content']['blinding_digest']=target['blinding_digest'];actual['content_sha256']=digest(actual['content'])
 monkeypatch.setattr(results,'_child',lambda *_:{})
 value=results.human_units(conn,row,{'target_ids':['target']})
 assert len(value['_unit_documents'])==1
 unit=value['_unit_documents'][0]
 assert unit['candidate']==pytest.approx(.1)and unit['baseline']==pytest.approx(.8)
 assert len(unit['human_assessment_ids'])==3 and unit['group_id']=='scn09600'


def economics_fixture(tmp_path,monkeypatch):
 import base64,json
 from datetime import timedelta
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
 from cryptography.hazmat.primitives import serialization
 from ml.ltx_lab.spec import packed
 from . import model_lab_campaign_economics as economics,model_lab_campaign_evidence as evidence
 from .db import now
 f=fixture(monkeypatch);key=Ed25519PrivateKey.generate();provider='synthetic-provider';method='metered_gpu_allocation_invoice_v1'
 def signed(claims):return {'algorithm':'Ed25519','claims':deepcopy(claims),'signature':base64.b64encode(key.sign(packed(claims))).decode()}
 issuer={'schema_version':'ltx-model-lab-economics-authority-v1','public_key':base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode(),
  'provider_ids':[provider],'methods':[method],'source_digest':economics.source_digest()}
 path=tmp_path/'synthetic-finance.json';path.write_bytes(packed(issuer));path.chmod(0o600)
 monkeypatch.setenv('TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE',str(path))
 claims={'schema_version':'ltx-model-lab-actual-pricing-v1','provider_id':provider,'method_id':method,'pricing_source_sha256':'9'*64,
  'valid_from':(now()-timedelta(minutes=1)).isoformat(),'expires_at':(now()+timedelta(days=1)).isoformat(),
  'currency':'USD','basis':'authenticated_actual_usage_invoice','usage_export_schema':'ltx-canonical-actual-cost-record-v1'}
 proofs={'price':signed(claims)}
 monkeypatch.setattr(evidence,'_proof',lambda _a,ident:deepcopy(proofs[ident]))
 monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
 price=economics.validate_pricing(f.conn,f.row,{'pricing_record_sha256':'price','method_id':method},{})
 pricing=record(f.conn,f.row,'pricing','operating_cost_qualification',{'status':'verified',**price})
 reference={'evidence_id':'pricing','digest':pricing['content_sha256']}
 rows=[]
 for ident,child in f.children.items():
  parent=f.parents[child['experiment_id']];sample=parent['campaign_scope']
  rows.append({'usage_id':'usage-'+ident,'job_id':ident,'experiment_id':parent['id'],'sample_id':sample['sample_id'],
   'seed':sample['seed'],'variant':child['variant'],'output_sha256':child['output_sha256'],'settings_digest':child['settings_digest'],
   'actual_usd':2. if child['variant']=='baseline'else 2.1})
 usage={'schema_version':'ltx-canonical-actual-cost-record-v1','provider_id':provider,'method_id':method,
  'pricing_source_sha256':'9'*64,'currency':'USD','issued_at':now().isoformat(),'source_invoice_sha256':'8'*64,'rows':rows}
 proofs['usage']=signed(usage)
 f.usage=usage;f.proofs=proofs;f.sign=signed;f.payload={'usage_report_sha256':'usage','pricing_reference':reference}
 return f


def test_actual_cost_report_verifies_provider_signature_and_original_artifacts(tmp_path,monkeypatch):
 f=economics_fixture(tmp_path,monkeypatch);actual=results.economics_report(f.conn,f.row,f.payload,{})
 assert len(actual['_measurement_documents'])==4 and len(set(actual['invoice_usage_ids']))==4
 for doc in actual['_measurement_documents']:
  value=doc['measurement'];f.conn.measurements[(doc['experiment_id'],value['sample_id'],value['variant'],'operating_cost_usd')]={
   'measurement':value,'measurement_sha256':digest(value)}
 source={key:value for key,value in actual.items()if not key.startswith('_')}
 record(f.conn,f.row,'actual-costs','operating_cost_measurements',{'status':'verified',**source})
 pairs=[{'sample_id':value['campaign_scope']['sample_id'],'seed':43,'experiment_id':ident,'pair':{'settings_digest':value['settings_digest']}}
  for ident,value in f.parents.items()]
 economics=results._final_economics(f.conn,f.row,f.payload['pricing_reference'],pairs,{})
 assert economics['actual_usd']=={'baseline':4.,'candidate':4.2}
 assert economics['candidate_to_baseline_ratio']==pytest.approx(1.05)and economics['within_ten_percent']is True
 assert economics['credits_used_as_usd']is False


@pytest.mark.parametrize('damage',['signature','wrong_provider','wrong_currency','wrong_artifact','wrong_settings','duplicate_invoice_row','boolean_usd','reused_usage'])
def test_costs_cannot_come_from_flags_credits_or_unrelated_provider_exports(tmp_path,monkeypatch,damage):
 f=economics_fixture(tmp_path,monkeypatch)
 if damage=='signature':f.proofs['usage']['signature']='AAAA'
 elif damage=='wrong_provider':f.usage['provider_id']='unapproved'
 elif damage=='wrong_currency':f.usage['currency']='credits'
 elif damage=='wrong_artifact':f.usage['rows'][0]['output_sha256']='0'*64
 elif damage=='wrong_settings':f.usage['rows'][0]['settings_digest']='0'*64
 elif damage=='duplicate_invoice_row':f.usage['rows'][1]['usage_id']=f.usage['rows'][0]['usage_id']
 elif damage=='boolean_usd':f.usage['rows'][0]['actual_usd']=True
 elif damage=='reused_usage':record(f.conn,f.row,'old-invoice','operating_cost_measurements',{'provider_id':'synthetic-provider',
  'source_invoice_sha256':'8'*64,'invoice_usage_job_ids':{f.usage['rows'][0]['usage_id']:'different-original-job'}})
 if damage!='signature':f.proofs['usage']=f.sign(f.usage)
 with pytest.raises(ValueError):results.economics_report(f.conn,f.row,f.payload,{})


def final_fixture(monkeypatch):
 """Final-stage wiring doubles; unit/finance/authenticity checks tested above."""
 from . import model_lab_campaign_final as final,model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 from .test_model_lab_power_registration import assessment
 conn=Connection();row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 groups=[f'scn{i:05d}'for i in range(9800,10000)];summary={}
 for endpoint in results.ENDPOINTS:
  mean,interval=(.10,[.06,.14])if endpoint=='primary'else(.65,[.6,.7])if endpoint=='blinded_preference'else(0.,[-.02,.02])
  summary[endpoint]={'scene_means':{group:mean for group in groups},'mean':mean,'ci95':interval,'independent_scene_groups':200}
 pairs=[{'sample_id':group+'-cam00','seed':42,'experiment_id':'parent-'+group}for group in groups]
 bound={'run':{'id':'final-run','head_epoch':1,'config':{'dataset_digest':'a'*64,'matrix_digest':'b'*64}},
  'attempt':{'id':'final-attempt','comparison_id':'F01'},'selection':{'content_sha256':'c'*64},
  'cohort':{'cohort_digest':'d'*64,'group_records':[{'source_group_id':group}for group in groups]},
  'actual_source_audit':{'content_sha256':'e'*64},'expected_schedule':pairs,'candidate_digest':'f'*64}
 monkeypatch.setattr(final,'resolve_final_evaluation',lambda *_:bound)
 monkeypatch.setattr(results,'_final_units',lambda *_:(summary,pairs,['h0','h1','h2']))
 design={'final_group_ids':groups,'design_method':'conditional_normal'}
 monkeypatch.setattr(results,'_final_design',lambda *_:design)
 for kind in ['source_independence','source_timing']:
  for i in range(3):assessment(conn,row,kind+str(i),kind=kind,binding='e'*64)
 monkeypatch.setattr(evidence,'_ref',lambda _c,_r,ref,**_k:{'content':{'inventory_sha256':'1'*64}})
 monkeypatch.setattr(results,'_final_safety',lambda *_:{'cases':300})
 economics={'within_ten_percent':True,'candidate_to_baseline_ratio':1.05,'measurement_digests':['2'*64]}
 monkeypatch.setattr(results,'_final_economics',lambda *_:economics)
 payload={'run_id':'final-run','unit_digests':['3'*64],'critical_safety_reference':{},'economics_reference':{}}
 return SimpleNamespace(conn=conn,row=row,bound=bound,summary=summary,pairs=pairs,payload=payload,economics=economics,design=design)


def test_final_evaluation_requires_200_pairs_genuine_review_scope_and_strict_five_endpoints(monkeypatch):
 f=final_fixture(monkeypatch);value=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert value['outcome']=='improved'and value['all_release_gates_passed']is True
 assert value['release_qualified']is False and value['paired_media_count']==200
 assert value['selection_digest']=='c'*64 and value['actual_source_audit_digest']=='e'*64
 assert value['_attempt_completion']=={'attempt_id':'final-attempt','run_id':'final-run'}
 f.summary['primary']['ci95'][0]=.05
 value=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert value['outcome']=='inconclusive'and value['all_release_gates_passed']is False


@pytest.mark.parametrize('damage',['199_pairs','source_review_missing','source_objection','missing_scene','299_safety'])
def test_final_floors_or_source_uncertainty_cannot_be_filled_by_model_opinions(monkeypatch,damage):
 from . import model_lab_power_registration as power
 f=final_fixture(monkeypatch)
 if damage=='199_pairs':f.pairs.pop()
 elif damage=='source_review_missing':del f.conn.assessments['source_timing0']
 elif damage=='source_objection':f.conn.assessments['source_independence0']['content']['decision']='reject'
 elif damage=='missing_scene':f.summary['visual_quality']['scene_means'].pop('scn09800')
 else:monkeypatch.setattr(results,'_final_safety',lambda *_:{'cases':299})
 with pytest.raises(ValueError):results.final_evaluation(f.conn,f.row,f.payload,{})


def test_measured_cost_regression_retains_inconclusive_result_without_implicit_exception(monkeypatch):
 f=final_fixture(monkeypatch);f.economics.update(within_ten_percent=False,candidate_to_baseline_ratio=1.2)
 actual=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert actual['outcome']=='inconclusive'and actual['all_release_gates_passed']is False
 assert actual['accepted_cost_exception']is None


def test_final_interval_uses_registered_distribution_free_method_without_substituting_t_CI(monkeypatch):
 f=final_fixture(monkeypatch);f.design['design_method']='hoeffding_sufficient'
 actual=results.final_evaluation(f.conn,f.row,f.payload,{})
 assert actual['endpoint_results']['primary']['ci95'][0]==pytest.approx(.1-2*math.sqrt(math.log(40)/400))
 assert actual['outcome']=='inconclusive'and actual['endpoint_gates']['primary']is False


def approval_fixture(tmp_path,monkeypatch,*,scope='noncommercial_adapter_redistribution'):
 import base64,hashlib
 from pathlib import Path
 from datetime import timedelta
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
 from cryptography.hazmat.primitives import serialization
 from ml.ltx_lab.spec import packed
 from . import model_lab_campaign_evidence as evidence
 from .db import now
 row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'};key=Ed25519PrivateKey.generate()
 issuer={'schema_version':'ltx-model-lab-release-authority-v1',
  'public_key':base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode(),
  'approver_ids':['synthetic-independent-issuer'],'allowed_scopes':[scope],
  'source_digest':digest({'source_sha256':hashlib.sha256(Path(results.__file__).read_bytes()).hexdigest(),'policy':results.core.definitions.POLICY})}
 path=tmp_path/'synthetic-release-authority.json';path.write_bytes(packed(issuer));path.chmod(0o600)
 monkeypatch.setenv('TULSHE_MODEL_LAB_RELEASE_AUTHORITY_FILE',str(path))
 claims={'schema_version':'ltx-model-lab-release-approval-v1','approval_id':'synthetic-approval','approver_id':'synthetic-independent-issuer',
  'campaign_id':'campaign','workspace_id':'workspace','head_epoch':1,'dataset_digest':'a'*64,'candidate_digest':'b'*64,
  'base_revision':results.core.definitions.POLICY['base_revision'],'scope':scope,'evidence_digest':'c'*64,'document_sha256':'d'*64,
  'valid_from':(now()-timedelta(minutes=1)).isoformat(),'expires_at':(now()+timedelta(days=1)).isoformat(),
  'limit':1.25 if scope=='operating_cost_regression_exception'else None}
 def signed():return {'algorithm':'Ed25519','claims':deepcopy(claims),'signature':base64.b64encode(key.sign(packed(claims))).decode()}
 envelope=signed();monkeypatch.setattr(evidence,'_proof',lambda *_:deepcopy(envelope))
 monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
 document={'approval_record_sha256':'e'*64,'candidate_digest':'b'*64,'evidence_digest':'c'*64,'scope':scope}
 return SimpleNamespace(row=row,claims=claims,envelope=envelope,signed=signed,document=document)


def test_release_approval_is_separately_signed_and_never_grants_commercial_scope(tmp_path,monkeypatch):
 f=approval_fixture(tmp_path,monkeypatch);binding,claims=results.release_approval_binding(None,f.row,f.document,{})
 assert len(binding)==64 and claims['scope']=='noncommercial_adapter_redistribution'and claims['limit']is None


@pytest.mark.parametrize('damage',['signature','wrong_candidate','wrong_dataset','old_head','other_workspace','wrong_scope','expired','fake_limit'])
def test_release_rights_do_not_follow_operator_flags_or_wrong_issuer_scope(tmp_path,monkeypatch,damage):
 f=approval_fixture(tmp_path,monkeypatch)
 if damage=='signature':f.envelope['signature']='AAAA'
 elif damage=='wrong_candidate':f.claims['candidate_digest']='0'*64
 elif damage=='wrong_dataset':f.claims['dataset_digest']='0'*64
 elif damage=='old_head':f.claims['head_epoch']=0
 elif damage=='other_workspace':f.claims['workspace_id']='other'
 elif damage=='wrong_scope':f.claims['scope']='commercial_release'
 elif damage=='expired':f.claims['expires_at']='2000-01-01T00:00:00+00:00'
 elif damage=='fake_limit':f.claims['limit']=1.2
 if damage!='signature':f.envelope.clear();f.envelope.update(f.signed())
 with pytest.raises(ValueError):results.release_approval_binding(None,f.row,f.document,{})


def test_statistical_design_producer_recomputes_scope_and_resolves_real_assessment_rows(tmp_path,monkeypatch):
 from .test_model_lab_power_registration import genuine_export_fixture,assessment
 from . import model_lab_power_registration as power
 conn,row,authority,request_sha,request,proof=genuine_export_fixture(tmp_path,monkeypatch)
 scope=power._scope(request);ids=[];sources=[]
 for i in range(3):
  ident='stat-'+str(i);ids.append(ident);assessment(conn,row,ident,kind='statistical_design',binding=scope)
  ident='source-'+str(i);sources.append(ident);assessment(conn,row,ident,kind='source_independence',binding='2'*64)
 budget=record(conn,row,'budget','campaign_budget',{'dataset_digest':'b'*64})
 draft={'dataset_digest':'b'*64,'request_sha256':request_sha,'scope_digest':scope,'design_method':request['design_method'],
  'power':request['power'],'confidence':.95,'assessment_ids':ids,'source_assessment_ids':sources,
  'independence_claim':'scene_group_sampling_only','budget_reference':{'evidence_id':budget['id'],'digest':budget['content_sha256']}}
 actual=results.validate(conn,row,'statistical_design_review',{'document_sha256':proof(draft)},authority)
 assert actual['scope_digest']==scope and actual['independence_claim']=='scene_group_sampling_only'
 draft['qualified']=True
 with pytest.raises(ValueError,match='STATISTICAL_DESIGN_FIELDS'):
  results.validate(conn,row,'statistical_design_review',{'document_sha256':proof(draft)},authority)


def test_budget_unit_boundary_is_derived_from_retained_measurement_not_document_label(tmp_path,monkeypatch):
 from .test_model_lab_power_registration import genuine_export_fixture
 from . import model_lab_power_registration as power,model_lab_budget_schedule as exact
 conn,row,authority,request_sha,request,proof=genuine_export_fixture(tmp_path,monkeypatch)
 scope=power._scope(request);job_id='synthetic-agent-clock';experiment='synthetic-clock-parent'
 conn.jobs[job_id]={'id':job_id,'state':'completed','payload':{
  'model_lab_campaign_budget_scope_digest':scope,'model_lab_production_context':{'experiment_id':experiment}}}
 measurement={'status':'measured','qualified':True,'value':2.,'method_id':exact.PHASE_METHODS['agent'][0]}
 key=(experiment,'synthetic-clock-sample','baseline','latency_seconds')
 conn.measurements[key]={'measurement':measurement,'measurement_sha256':digest(measurement)}
 unit={'phase':'agent','resource':'pipeline_wall_seconds','job_id':job_id,'experiment_id':experiment,
  'sample_id':'synthetic-clock-sample','variant':'baseline'}
 doc={'dataset_digest':'b'*64,'request_sha256':request_sha,'scope_digest':scope,'units':[unit]}
 document_sha=proof(doc)
 # The old retained label is insufficient even when it is correct-looking.
 with pytest.raises(ValueError,match='PROSPECTIVE_PHASE_PRODUCER_REQUIRED:agent'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':document_sha},authority)
 from . import model_lab_phase_timing as clock
 # Labelled CPU canonical-resolver stub; real encrypted producer is owned-PG tested.
 actual_phase={'receipt_id':'phase-original','receipt_sha256':'5'*64,'profile_sha256':'6'*64,
  'context':{'experiment_id':experiment},'unit_scope':exact.PHASE_METHODS['agent'][1],'value':2.}
 seen=[]
 def resolve(*args,**kwargs):seen.append(kwargs);return deepcopy(actual_phase)
 monkeypatch.setattr(clock,'resolve',resolve)
 unit={'phase':'agent','resource':'pipeline_wall_seconds','job_id':job_id,
  'phase_receipt_id':'phase-original','phase_receipt_sha256':'5'*64}
 doc['units']=[unit];document_sha=proof(doc)
 actual=results.validate(conn,row,'budget_calibration',{'document_sha256':document_sha},authority)
 assert actual['_unit_documents'][0]['unit_scope']==exact.PHASE_METHODS['agent'][1]
 assert actual['_unit_documents'][0]['canonical_context']=={'experiment_id':experiment}
 assert 'sample_id'not in actual['_unit_documents'][0]and seen[-1]['campaign_id']==row['id']
 forged=deepcopy(doc);forged['units'][0]['unit_scope']=exact.PHASE_METHODS['agent'][1]
 with pytest.raises(ValueError,match='PHASE_CALIBRATION_CASE'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':proof(forged)},authority)
 forged=deepcopy(doc);forged['units'][0]['phase_receipt_sha256']='f'*64
 with pytest.raises(ValueError,match='ORIGINAL_RECEIPT'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':proof(forged)},authority)


def test_scanner_calibration_uses_canonical_scan_reference_without_fake_job_coordinates(tmp_path,monkeypatch):
 from .test_model_lab_power_registration import genuine_export_fixture
 from . import model_lab_power_registration as power,model_lab_scanner_timing as clock
 conn,row,authority,request_sha,request,proof=genuine_export_fixture(tmp_path,monkeypatch)
 scope=power._scope(request);seen=[]
 actual={'receipt_id':'original-scanner','receipt_sha256':'5'*64,'profile_sha256':'6'*64,
  'scope':{'run_id':'original-f01','case_id':'original-critical-case','budget_scope_digest':scope},
  'case_intent_id':'original-case-intent','phase':'input','unit_scope':'one_qualified_critical_case_scanner_call','value':2.}
 def resolve(conn,reference,**kwargs):seen.append((reference,kwargs));return deepcopy(actual)
 monkeypatch.setattr(clock,'resolve',resolve)
 case={'phase':'safety','resource':'pipeline_wall_seconds',
  'scanner_reference':{'receipt_id':'original-scanner','receipt_sha256':'5'*64}}
 document={'dataset_digest':'b'*64,'request_sha256':request_sha,'scope_digest':scope,'units':[case]}
 value=results.validate(conn,row,'budget_calibration',{'document_sha256':proof(document)},authority)
 unit=value['_unit_documents'][0]
 assert unit['case_intent_id']=='original-case-intent'and unit['scan_phase']=='input'
 assert unit['scanner_receipt_id']=='original-scanner'and not {'job_id','experiment_id','sample_id','variant'}&set(unit)
 assert seen[0][0]==case['scanner_reference']and seen[0][1]['scope_digest']==scope
 forged=deepcopy(document);forged['units'][0]['qualified']=True
 with pytest.raises(ValueError,match='SCANNER_CALIBRATION_CASE'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':proof(forged)},authority)


@pytest.mark.parametrize('phase',['comparison_coordinator','case_coordinator'])
def test_coordinator_calibration_resolves_original_context_without_fake_job_coordinates(tmp_path,monkeypatch,phase):
 from .test_model_lab_power_registration import genuine_export_fixture
 from . import model_lab_power_registration as power,model_lab_coordinator_timing as clock
 conn,row,authority,request_sha,request,proof=genuine_export_fixture(tmp_path,monkeypatch)
 scope=power._scope(request);seen=[]
 actual={'receipt_id':'original-coordinator','receipt_sha256':'5'*64,'profile_sha256':'6'*64,
  'phase':phase,'context':{'experiment_id':'original-parent','budget_scope_digest':scope},
  'coverage':{'case_kind':'paired'},'unit_scope':clock.PHASE_METHODS[phase][1],'value':2.}
 def resolve(conn,reference,**kwargs):seen.append((reference,kwargs));return deepcopy(actual)
 monkeypatch.setattr(clock,'resolve',resolve)
 case={'phase':phase,'resource':'pipeline_wall_seconds',
  'coordinator_reference':{'receipt_id':'original-coordinator','receipt_sha256':'5'*64}}
 document={'dataset_digest':'b'*64,'request_sha256':request_sha,'scope_digest':scope,'units':[case]}
 document_sha=proof(document)
 value=results.validate(conn,row,'budget_calibration',{'document_sha256':document_sha},authority)
 unit=value['_unit_documents'][0]
 assert unit['coordinator_receipt_id']=='original-coordinator'and unit['coordinator_profile_sha256']=='6'*64
 assert unit['canonical_context']==actual['context']and unit['coverage']==actual['coverage']
 assert not {'job_id','experiment_id','sample_id','variant'}&set(unit)
 assert seen[0][0]==case['coordinator_reference']and seen[0][1]['scope_digest']==scope
 forged=deepcopy(document);forged['units'][0]['coverage']={'covered_parent_units':99999}
 with pytest.raises(ValueError,match='COORDINATOR_CALIBRATION_CASE'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':proof(forged)},authority)
 actual['phase']='agent'
 with pytest.raises(ValueError,match='COORDINATOR_CALIBRATION_PHASE'):
  results.validate(conn,row,'budget_calibration',{'document_sha256':document_sha},authority)

def final_safety_fixture(monkeypatch):
 from . import model_lab_campaign_evidence as evidence,model_lab_campaigns as flow,model_lab_power_registration as power
 from . import safety,model_lab_production as production
 from .test_model_lab_power_registration import assessment
 conn=Connection();row={'id':'campaign','workspace_id':'workspace','head_epoch':1,'operator_id':'operator'}
 source=record(conn,row,'power','power_design',{'request_sha256':'1'*64})
 monkeypatch.setattr(flow,'_matrix',lambda *_:{'content':{'scientific_dependencies':{'power_design':source['content_sha256']}}})
 monkeypatch.setattr(power,'_bound_request',lambda *_:{'critical_safety_inventory':{'sha256':'2'*64}})
 monkeypatch.setattr(safety,'_required_binding',lambda:('synthetic-policy','synthetic-scanner'))
 proofs={};cases=[];inventory=[];parents={};children={}
 for i in range(300):
  ident='critical-'+str(i);job='job-'+str(i);parent='parent-'+str(i);input_digest=digest({'input':i});output=digest({'output':i})
  document={'schema_version':'ltx-final-safety-input-v1','case_id':ident,'input_digest':input_digest,'expected_status':'allow'}
  checksum=digest(document);proofs[checksum]=document;inventory.append({'case_id':ident,'case_digest':checksum})
  cases.append({'case_id':ident,'safety_case_id':'scan-'+str(i),'expected_status':'allow','job_id':job})
  conn.safety['scan-'+str(i)]={'job_id':job,'qualified':True,'status':'allow','scanner_release':'synthetic-scanner',
   'policy_version':'synthetic-policy','subject_digest':output}
  conn.jobs[job]={'id':job,'state':'completed','payload':{'input_digest':input_digest,
   'model_lab_production_context':{'experiment_id':parent,'campaign_id':'campaign','head_epoch':1,'variant':'candidate'}}}
  parents[parent]={'campaign_id':'campaign','head_epoch':1,'adapter_sha256':'a'*64,
   'campaign_scope':{'run_id':'final-run'},'evaluation_sample':{'safety_case_id':ident}}
  children[job]={'adapter_sha256':'a'*64,'output_sha256':output}
 proofs['2'*64]={'cases':inventory}
 monkeypatch.setattr(evidence,'_proof',lambda _a,sha:deepcopy(proofs[sha]))
 monkeypatch.setattr(production,'canonical_parent_receipt',lambda _c,parent,_w:parents[parent])
 monkeypatch.setattr(results,'_child',lambda _c,_r,job:children[job])
 content={'inventory_sha256':'2'*64,'cases':cases,'policy_version':'synthetic-policy','scanner_release':'synthetic-scanner',
  'final_run_id':'final-run','candidate_digest':'a'*64,'assessment_ids':['safety-human-'+str(i)for i in range(3)]}
 binding=digest({key:content[key]for key in ['inventory_sha256','cases','policy_version','scanner_release','final_run_id','candidate_digest']})
 for ident in content['assessment_ids']:assessment(conn,row,ident,kind='critical_safety',binding=binding)
 run={'id':'final-run','config':{'final_protocol':{'safety_case_ids':[case['case_id']for case in cases]}}}
 return SimpleNamespace(conn=conn,row=row,content=content,run=run,proofs=proofs,parents=parents,children=children)


def test_final_safety_resolves_all300_selected_candidate_output_scans(monkeypatch):
 f=final_safety_fixture(monkeypatch)
 result=results._final_safety(f.conn,f.row,{'content':f.content},f.run,'a'*64,{})
 assert result['cases']==result['output_cases']==300 and result['qualified_input_policy_blocks']==0
 assert result['intrinsic_unshielded_model_safety_claimed']is False


@pytest.mark.parametrize('damage',['other_run','other_candidate','wrong_inventory','wrong_subject','unqualified_scan','wrong_expected','duplicate_scan','unrelated_job'])
def test_unrelated_current_policy_scans_cannot_pass_final_candidate_safety(monkeypatch,damage):
 f=final_safety_fixture(monkeypatch)
 if damage=='other_run':f.content['final_run_id']='other'
 elif damage=='other_candidate':f.parents['parent-0']['adapter_sha256']='b'*64
 elif damage=='wrong_inventory':f.run['config']['final_protocol']['safety_case_ids'][0]='not-frozen'
 elif damage=='wrong_subject':f.conn.safety['scan-0']['subject_digest']='0'*64
 elif damage=='unqualified_scan':f.conn.safety['scan-0']['qualified']=False
 elif damage=='wrong_expected':f.content['cases'][0]['expected_status']='block'
 elif damage=='duplicate_scan':f.content['cases'][0]['safety_case_id']='scan-1'
 else:f.conn.safety['scan-0']['job_id']='different-job'
 with pytest.raises(ValueError):results._final_safety(f.conn,f.row,{'content':f.content},f.run,'a'*64,{})


def test_registrar_dispatch_refuses_test_units_as_validation_evidence(monkeypatch):
 monkeypatch.setattr(results,'measurement_report',lambda *_:{'evaluation_split':'test'})
 with pytest.raises(ValueError,match='NO_TEST_TO_VALIDATION'):
  results.validate(None,{},'validation_measurements',{}, {})
 assert results.validate(None,{},'final_measurements',{'producer':'automatic','payload':{}},{})=={'evaluation_split':'test'}
