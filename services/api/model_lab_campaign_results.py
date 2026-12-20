"""Typed measurement and comparison finalization from canonical native outputs.

Only the signed local verifier bridge calls these functions. Browser bodies
cannot select paths, measured values, qualification flags or experiment outcomes.
"""
from copy import deepcopy
import hashlib,math,statistics,re
from .db import digest,jsonb,uid,now
from . import model_lab_curriculum as core,model_lab_endpoint_protocol as ep

ENDPOINTS={'primary':'camera_compliance','prompt_adherence':'prompt_adherence',
 'temporal_stability':'temporal_consistency','visual_quality':'human_consensus','blinded_preference':'human_consensus'}


def require(value,code):
 if not value:raise ValueError(code)


def paired_interval(values):
 require(type(values)is list and all(type(v)in{int,float}and math.isfinite(v)for v in values),'SCIENTIFIC_INTERVAL_VALUES')
 n=len(values)
 if n<2:return None
 # Conservative Student-t critical values (df>=30 uses df30), conditional on
 # the independent-scene model. Camera views and seeds never increase n.
 critical=.001+(12.706,4.303,3.182,2.776,2.571,2.447,2.365,2.306,2.262,2.228,
  2.201,2.179,2.160,2.145,2.131,2.120,2.110,2.101,2.093,2.086,
  2.080,2.074,2.069,2.064,2.060,2.056,2.052,2.048,2.045,2.043)[min(n-2,29)]
 mean=statistics.fmean(values);half=critical*statistics.stdev(values)/math.sqrt(n)
 return [mean-half,mean+half]


def _score(value):
 require(type(value)in{int,float}and math.isfinite(value)and 0<=value<=1,'SCIENTIFIC_MEASUREMENT_VALUE')
 return value


def _protocol_binding(metric,*records):
 require(ep.qualified(metric),'SCIENTIFIC_CURRENT_QUALIFIED_METRIC')
 selected=ep.selection(metric)
 for value in records:
  if selected is None:
   require('endpoint_protocol'not in value,'SCIENTIFIC_LEGACY_ENDPOINT_RESELECTION')
  else:
   require(value.get('endpoint_protocol')==selected
    and value.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256'],
    'SCIENTIFIC_PROSPECTIVE_ENDPOINT_PROTOCOL')
 return selected


def _unit_request(metric):
 selected=ep.selection(metric)
 return {'schema_version':ep.POWER_REQUEST,'endpoint_protocol':selected}if selected is not None else {}


def _current_perceived_certificate(conn,row,metric):
 from . import model_lab_perceived_qualification as qualification,model_lab_grounded_qualification as shared
 issuer,pin=qualification.issuer_profile(row)
 require(metric.get('issuer_profile_sha256')==pin and metric.get('source_sha256')==qualification.source_digest()
  and metric.get('dataset_digest')==issuer['dataset_digest']
  and metric.get('statistical_protocol_sha256')==issuer['statistical_protocol_sha256']
  and shared._timestamp(metric['expires_at'])>now(),'SCIENTIFIC_CURRENT_PERCEIVED_ISSUER')
 shared._active(conn,row,issuer['issuer_id'])


def canonical_perceived_design(conn,row,metric,settings,matrix,power_record,authority):
 """Reopen current design/review custody without replaying pre-exposure gates.

 A completed final run has legitimately spent its heldout exposure admission;
 rerunning the initial no-exposure power admission would make final reporting
 impossible. Revalidate original current typed records and their exact human
 statistical approval instead, without creating a new power/cohort admission.
 """
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 from tools import ltx_cohort_proposal as planner
 selected=_protocol_binding(metric['content'],settings['content'],matrix,power_record['content'])
 require(selected is not None,'SCIENTIFIC_PERCEIVED_DESIGN_REQUIRED')
 _current_perceived_certificate(conn,row,metric['content'])
 actual_authority,authority_sha=evidence._authority()
 require(digest(actual_authority)==digest(authority),'SCIENTIFIC_CURRENT_DESIGN_AUTHORITY')
 for value,kind in [(metric,'metric_qualification'),(settings,'inference_settings'),(power_record,'power_design')]:
  require(value['campaign_id']==row['id']and value['workspace_id']==row['workspace_id']
   and value['head_epoch']==row['head_epoch']and value['kind']==kind and value['authority_sha256']==authority_sha
   and digest(value['content'])==value['content_sha256'],'SCIENTIFIC_CURRENT_DESIGN_RECORD')
 dataset=metric['content']['dataset_digest']
 require(settings['content'].get('dataset_digest')==power_record['content'].get('dataset_digest')==dataset
  and matrix.get('dataset_digest',dataset)==dataset,'SCIENTIFIC_CURRENT_DESIGN_DATASET')
 require(matrix['scientific_dependencies']['metric_qualification']==metric['content_sha256']
  and matrix['scientific_dependencies']['power_design']==power_record['content_sha256'],
  'SCIENTIFIC_CURRENT_DESIGN_DEPENDENCIES')
 request=power._bound_request(authority,power_record['content']['request_sha256'])
 require(ep.request_selection(request)==selected and request['canonical_references']['qualified_metric_receipt']==
  {'evidence_id':metric['id'],'digest':metric['content_sha256']}
  and request['canonical_references']['inference_settings_record']=={'evidence_id':settings['id'],'digest':settings['content_sha256']},
  'SCIENTIFIC_CURRENT_DESIGN_REFERENCES')
 require(request['training']['manifest_digest']==dataset,'SCIENTIFIC_CURRENT_DESIGN_DATASET')
 protocol=planner.statistical_protocol(request)
 require(power_record['content'].get('statistical_protocol')==metric['content'].get('statistical_protocol')==protocol,
  'SCIENTIFIC_CURRENT_STATISTICAL_DOCUMENT')
 scoped=dict(row,_dataset_digest=metric['content']['dataset_digest'],_authority_sha256=authority_sha)
 record=power._typed_ref(conn,scoped,request['canonical_references']['statistical_design_review'],'statistical_design_review')
 content=record['content'];binding=power._scope(request)
 power._endpoint_binding(request,metric['content'],settings['content'],content)
 require(content.get('statistical_protocol')==protocol and content.get('scope_digest')==binding
  and content.get('design_method')==request['design_method']and content.get('power')==request['power']
  and content.get('confidence')==protocol['confidence'],'SCIENTIFIC_CURRENT_STATISTICAL_APPROVAL')
 power._assessments(conn,scoped,content.get('assessment_ids'),kind='statistical_design',binding=binding)
 return request,protocol


def _sample(parent,cfg):
 sample=parent.get('evaluation_sample')or parent.get('campaign_scope')
 require(type(sample)is dict and type(sample.get('sample_id'))is str
  and re.fullmatch(r'scn[0-9]{5}-cam(?:0[0-9]|1[0-5])',sample['sample_id'])
  and type(sample.get('seed'))is int,'SCIENTIFIC_MEASUREMENT_SOURCE_SAMPLE')
 require(any(value.get('id')==sample['sample_id']and value.get('seed')==sample['seed']
  for value in cfg['evaluation']['samples']),'SCIENTIFIC_MEASUREMENT_FROZEN_SAMPLE')
 return sample


def _protocol(conn,row,run):
 from . import model_lab_campaign_evidence as evidence,model_lab_campaigns as flow
 matrix=flow._matrix(conn,row)['content']
 checksum=matrix['scientific_dependencies']['metric_qualification']
 metric=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',
  (row['id'],checksum)).fetchone()
 require(metric and metric['kind']=='metric_qualification'and metric['head_epoch']==row['head_epoch']
  and digest(metric['content'])==checksum and metric['content'].get('qualification',{}).get('qualified')is True
  and not metric['content']['qualification'].get('blockers'),'SCIENTIFIC_CURRENT_QUALIFIED_METRIC')
 settings=evidence._ref(conn,row,run['config']['inference_settings'],kinds={'inference_settings'})
 _protocol_binding(metric['content'],settings['content'],matrix,run['config'])
 return metric,settings


def _parent(conn,row,ident):
 from .model_lab_production import canonical_parent_receipt
 value=canonical_parent_receipt(conn,ident,row['workspace_id'])
 require(value['campaign_id']==row['id']and value['head_epoch']==row['head_epoch']and value['state']=='completed'
  and value['all_agent_jobs_completed']is True,'SCIENTIFIC_ACTUAL_SEVEN_AGENT_PARENT')
 return value


def _child(conn,row,ident):
 from .model_lab_production_jobs import canonical_child_receipt
 value=canonical_child_receipt(conn,ident,row['workspace_id']);_parent(conn,row,value['experiment_id'])
 require(value.get('state')=='completed'and value.get('native_execution_verified')is True
  and value['native_process_drained']is True and value['prior_profile_restored']is True,'SCIENTIFIC_ACTUAL_NATIVE_CUSTODY')
 return value


def measurement_report(conn,row,payload,authority):
 """Authenticate actual paired output identities and the qualified reporter.

 The report is covered by the outer trusted verifier signature. Every numeric
 entry has a frozen method certificate and exact retained job/artifact/settings
 identity; no caller-provided status/qualified boolean is accepted.
 """
 from . import model_lab_campaign_evidence as evidence,model_lab_metrics as metrics
 from .model_lab_power_registration import _case_settings
 require(set(payload)=={'report_sha256','metric_reference','settings_reference'},'SCIENTIFIC_MEASUREMENT_SCHEMA')
 metric=evidence._ref(conn,row,payload['metric_reference'],kinds={'metric_qualification'})
 settings=evidence._ref(conn,row,payload['settings_reference'],kinds={'inference_settings'})
 require(ep.qualified(metric['content']),'SCIENTIFIC_MEASUREMENT_UNQUALIFIED_REPORTER')
 selected=_protocol_binding(metric['content'],settings['content'])
 report=evidence._proof(authority,payload['report_sha256'])
 fields={'schema_version','campaign_id','head_epoch','dataset_digest','method_source_sha256','cases'}
 if selected is not None:fields.add('endpoint_protocol')
 require(type(report)is dict and set(report)==fields
  and report['schema_version']==ep.report_schema(metric['content'])and report['campaign_id']==row['id']
  and (selected is None or report['endpoint_protocol']==selected)
  and report['head_epoch']==row['head_epoch']and report['dataset_digest']==metric['content']['dataset_digest']
  and report['method_source_sha256']==metric['content']['source_sha256']
  and type(report['cases'])is list and 1<=len(report['cases'])<=10000,'SCIENTIFIC_MEASUREMENT_SOURCE')
 if metric['content'].get('execution_mode')=='annotation_assisted':
  if selected is None:from .model_lab_grounded_qualification import validate_measurement_report
  else:from .model_lab_perceived_qualification import validate_measurement_report
  validate_measurement_report(conn,row,report,metric,authority)
 documents=[];measurements=[];seen=set();parents=set();splits=set()
 for case in report['cases']:
  fields={'experiment_id','source_sample_id','group_id','seed','official_evaluation_manifest_digest','baseline_job_id','candidate_job_id','endpoints'}
  require(type(case)is dict and set(case)==fields and type(case['source_sample_id'])is str
   and re.fullmatch(r'scn[0-9]{5}-cam(?:0[0-9]|1[0-5])',case['source_sample_id'])
   and case['group_id']==case['source_sample_id'].split('-')[0]
   and type(case['seed'])is int,'SCIENTIFIC_MEASUREMENT_CASE')
  baseline=_child(conn,row,case['baseline_job_id']);candidate=_child(conn,row,case['candidate_job_id'])if case['candidate_job_id']else None
  parent=_parent(conn,row,case['experiment_id']);parents.add(parent['id'])
  control=parent.get('campaign_scope',{}).get('control_kind')=='base-only'
  require((candidate is None)==control,'SCIENTIFIC_BASELINE_CONTROL_VARIANTS')
  require(baseline['experiment_id']==parent['id']and baseline['variant']=='baseline'
   and baseline['pair_digest']==parent['pair_digest']
   and (control or candidate['experiment_id']==parent['id']and candidate['variant']=='candidate'and candidate['pair_digest']==parent['pair_digest'])
   and parent['settings_digest']==_case_settings(settings,case['seed']),
   'SCIENTIFIC_MEASUREMENT_ACTUAL_PAIR')
  cfg=conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(parent['id'],)).fetchone()['config']
  sample=_sample(parent,cfg)
  require(sample['sample_id']==case['source_sample_id']and sample['seed']==case['seed'],'SCIENTIFIC_MEASUREMENT_SOURCE_SAMPLE')
  if selected is not None and sample.get('comparison_id')=='F01':
   from .model_lab_campaign_final import _bound_record
   actual=_bound_record(conn,row,'actual_final_source_audit',sample['run_id'])['content']
   require(case['official_evaluation_manifest_digest']==actual['official_evaluation_manifest_digest'],
    'SCIENTIFIC_MEASUREMENT_ACTUAL_FINAL_MANIFEST')
  else:require(case['official_evaluation_manifest_digest']in metric['content'].get('supported_evaluation_manifests',[]),
   'SCIENTIFIC_MEASUREMENT_QUALIFIED_VALIDATION_DOMAIN')
  split='test'if sample.get('comparison_id')=='F01'else'validation';splits.add(split)
  require(type(case['endpoints'])is dict and set(case['endpoints'])=={'primary','prompt_adherence','temporal_stability'},'SCIENTIFIC_AUTOMATIC_ENDPOINTS')
  for endpoint,values in case['endpoints'].items():
   variants=('baseline',)if control else('baseline','candidate')
   require(type(values)is dict and set(values)==set(variants)|{'method_id','raw'},'SCIENTIFIC_AUTOMATIC_OBSERVATION')
   method=ep.method_id(metric['content'],endpoint);metric_id=ep.metric_id(metric['content'],endpoint)
   require(method and values['method_id']==method,'SCIENTIFIC_MEASUREMENT_QUALIFIED_METHOD')
   for variant in variants:
    score=_score(values[variant])
    key=(parent['id'],case['source_sample_id'],variant,metric_id);require(key not in seen,'SCIENTIFIC_DUPLICATE_MEASUREMENT');seen.add(key)
    sample_cfg=next((value for value in cfg['evaluation']['samples']if value['id']==case['source_sample_id']),None)
    require(sample_cfg and sample_cfg['seed']==case['seed'],'SCIENTIFIC_MEASUREMENT_FROZEN_SAMPLE')
    record={'sample_id':case['source_sample_id'],'variant':variant,'metric_id':metric_id,
     'cohort_digest':cfg['evaluation']['cohort_digest'],'prompt_digest':sample_cfg['prompt_digest'],
     'seed':case['seed'],'settings_digest':cfg['evaluation']['settings_digest'],
     'version_id':cfg['baseline_version_id']if variant=='baseline'else None,'status':'measured','qualified':True,
     'method_id':method,'reason':'Authenticated post-generation verifier report, bound to original retained native outputs.',
     'value':score,'raw':values['raw']}
    # The authoritative verifier certificate is current. This validation view
    # does not rewrite an older production parent's immutable configuration.
    view=deepcopy(cfg);view['evaluation']['qualified_methods']={metric_id:method}
    checked=metrics.validate(record,view,None)
    old=conn.execute('SELECT measurement_sha256 FROM model_lab_measurements WHERE experiment_id=%s AND sample_id=%s AND variant=%s AND metric_id=%s',key).fetchone()
    require(not old or old['measurement_sha256']==digest(checked),'SCIENTIFIC_MEASUREMENT_IMMUTABLE')
    measurements.append({'experiment_id':parent['id'],'measurement':checked,'measurement_sha256':digest(checked)})
   unit={'schema_version':ep.unit_schema(metric['content'],control=control),
    'evaluation_split':split,'campaign_id':row['id'],'workspace_id':row['workspace_id'],
    'head_epoch':row['head_epoch'],'training_manifest_digest':metric['content']['dataset_digest'],
    'official_evaluation_manifest_digest':case['official_evaluation_manifest_digest'],'sample_id':case['source_sample_id'],
    'group_id':case['group_id'],'seed':case['seed'],'endpoint':endpoint,'inference_settings_digest':settings['content']['settings_digest'],
    'qualified_metric_receipt_digest':metric['content_sha256'],'metric_id':metric_id,'method_id':method,
    'baseline_job_id':baseline['id'],'candidate_job_id':candidate['id']if candidate else None,'baseline_artifact_sha256':baseline['output_sha256'],
    'candidate_artifact_sha256':candidate['output_sha256']if candidate else None,'baseline':values['baseline'],'candidate':values.get('candidate'),
    'status':'measured','human_assessment_ids':[]}
   if selected is not None:unit['endpoint_protocol']=deepcopy(selected)
   documents.append(unit)
 require(len(splits)==1,'SCIENTIFIC_MEASUREMENT_SPLITS_MIXED')
 result={'dataset_digest':metric['content']['dataset_digest'],'report_sha256':payload['report_sha256'],'evaluation_split':next(iter(splits)),
  'unit_digests':sorted(digest(value)for value in documents),'canonical_parent_ids':sorted(parents),
  'metric_reference':payload['metric_reference'],'settings_reference':payload['settings_reference'],
  'blind_assignments':{},'_unit_documents':documents,'_measurement_documents':measurements}
 if selected is not None:result.update(endpoint_protocol=selected,statistical_protocol_sha256=selected['statistical_protocol_sha256'])
 return result


def human_units(conn,row,payload):
 """Derive human values from actual independent authenticated submissions."""
 from . import model_lab_power_registration as power
 require(set(payload)=={'target_ids'}and type(payload['target_ids'])is list and payload['target_ids']
  and len(payload['target_ids'])<=10000 and len(set(payload['target_ids']))==len(payload['target_ids']),'SCIENTIFIC_HUMAN_TARGETS')
 documents=[];assignments={};splits=set()
 for ident in sorted(payload['target_ids']):
  target=conn.execute('SELECT * FROM model_lab_campaign_review_targets WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
   (ident,row['id'],row['workspace_id'])).fetchone()
  require(target and target['head_epoch']==row['head_epoch']and digest(target['scope'])==target['target_digest'],'SCIENTIFIC_HUMAN_TARGET_CHANGED')
  conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('campaign-review-target:'+target['id'],))
  require(target['kind']in{'visual_quality','blinded_preference'},'SCIENTIFIC_HUMAN_ENDPOINT')
  from .model_lab_campaign_assessments import _order
  _order(target)
  for variant in('baseline','candidate'):_child(conn,row,target['scope'][variant+'_job_id'])
  ids=conn.execute('SELECT id FROM model_lab_campaign_assessments WHERE campaign_id=%s AND head_epoch=%s AND kind=%s AND evidence_digest=%s ORDER BY id',
   (row['id'],row['head_epoch'],target['kind'],target['target_digest'])).fetchall()
  reviews=power._assessments(conn,row,[value['id']for value in ids],kind=target['kind'],binding=target['target_digest'])
  scores=[value['content']['scores']for value in reviews]
  if target['kind']=='blinded_preference':
   baseline=.5;candidate=statistics.fmean(1. if value['candidate']>value['baseline']else 0. if value['candidate']<value['baseline']else .5 for value in scores)
  else:baseline=statistics.fmean(value['baseline']for value in scores);candidate=statistics.fmean(value['candidate']for value in scores)
  unit={**target['scope'],'baseline':baseline,'candidate':candidate,'status':'measured','human_assessment_ids':[value['id']for value in reviews]}
  documents.append(unit);assignments[target['target_digest']]=target['blinding_digest'];splits.add(unit['evaluation_split'])
 require(len(splits)==1 and len({value['training_manifest_digest']for value in documents})==1,'SCIENTIFIC_HUMAN_SPLITS_MIXED')
 result={'dataset_digest':documents[0]['training_manifest_digest'],'unit_digests':sorted(digest(value)for value in documents),
  'target_ids':payload['target_ids'],'blind_assignments':assignments,'evaluation_split':next(iter(splits)),'_unit_documents':documents}
 selections=[v.get('endpoint_protocol')for v in documents]
 require(all(v==selections[0]for v in selections),'SCIENTIFIC_HUMAN_ENDPOINTS_MIXED')
 if selections[0]is not None:
  selected=ep.validate_selection(selections[0]);result.update(endpoint_protocol=selected,
   statistical_protocol_sha256=selected['statistical_protocol_sha256'])
 return result


def comparison_result(conn,row,payload,*,allow_completed=False,expected_receipt_id=None):
 require(set(payload)=={'attempt_id','unit_digests'},'SCIENTIFIC_TECHNIQUE_SCHEMA')
 attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND campaign_id=%s',(payload['attempt_id'],row['id'])).fetchone()
 require(attempt and attempt['status']in({'awaiting_evaluation','completed'}if allow_completed else{'awaiting_evaluation'}),'SCIENTIFIC_ORIGINAL_COMPARISON_NOT_EXECUTED')
 if attempt['status']=='completed':require(expected_receipt_id is not None and attempt['receipt_id']==expected_receipt_id,'SCIENTIFIC_COMPLETED_RECEIPT_BINDING')
 run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(attempt['run_id'],)).fetchone()
 require(run and run['head_epoch']==row['head_epoch']and run['campaign_id']==row['id']and run['workspace_id']==row['workspace_id']
  and digest(run['config'])==run['config_sha256'],'SCIENTIFIC_COMPARISON_RUN_CHANGED')
 binding=attempt.get('execution_config')or attempt['config'];binding_sha=attempt.get('execution_config_sha256')or attempt['config_sha256']
 require(digest(binding)==binding_sha,'SCIENTIFIC_COMPARISON_RECIPE_CHANGED')
 calls=conn.execute('SELECT c.*,j.state,j.workspace_id,j.user_id,j.payload FROM model_lab_campaign_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.attempt_id=%s ORDER BY c.created_at,c.slot',(attempt['id'],)).fetchall()
 roles={'data_developer','training_developer','evaluation_developer','data_verifier','training_verifier','evaluation_verifier','master'}
 require(9<=len(calls)<=16 and len({value['job_id']for value in calls})==len(calls)
  and {value['role']for value in calls}==roles and all(value['state']=='completed'
  and value['workspace_id']==row['workspace_id']and value['user_id']==run['operator_id']
  and value['payload'].get('internal_purpose')=='model_lab_campaign'
  and value['payload'].get('capability_id')==run['config']['agent_capability_id']
  and value['payload'].get('model_lab_campaign_context',{}).get('run_id')==run['id']
  and value['payload'].get('model_lab_campaign_context',{}).get('attempt_id')==attempt['id']
  and value['payload'].get('model_lab_campaign_context',{}).get('config_sha256')==run['config_sha256']
  and value['payload'].get('model_lab_campaign_context',{}).get('role')==value['role']
  and value['payload'].get('model_lab_campaign_context',{}).get('slot')==value['slot']
  and value['payload'].get('model_lab_campaign_context',{}).get('round')==value['round']
  and value['decision_sha256']==digest(value['decision'])for value in calls),'SCIENTIFIC_COMPARISON_SEVEN_REAL_AGENTS')
 latest={value['role']:value['decision']for value in calls}
 require(all(latest[role]['verdict']=='accept'for role in('master','data_verifier','training_verifier','evaluation_verifier')),'SCIENTIFIC_COMPARISON_VERIFIER_OBJECTION')
 if binding.get('native_config')is not None:
  from services.model_lab import campaign_native
  dispatch=conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s',(attempt['native_action_id'],)).fetchone()
  require(dispatch and dispatch['status']=='completed'and digest(dispatch['receipt'])==dispatch['receipt_sha256'],'SCIENTIFIC_COMPARISON_NATIVE_MISSING')
  effective={**attempt,'config':binding,'config_sha256':binding_sha};claims=campaign_native.verify_host_receipt(dispatch['receipt'],run,effective)
  candidate=claims['adapter_sha256']
 else:candidate=None
 pairs=conn.execute('SELECT * FROM model_lab_campaign_pairs WHERE attempt_id=%s ORDER BY sample_id,seed',(attempt['id'],)).fetchall()
 expected={(value['sample_id'],value['seed'])for value in binding['inference_schedule']}
 require({(value['sample_id'],value['seed'])for value in pairs}==expected,'SCIENTIFIC_COMPARISON_ALL_CASES')
 parents={pair['experiment_id']:_parent(conn,row,pair['experiment_id'])for pair in pairs}
 require(all(digest(pair['pair'])==pair['pair_sha256']and pair['pair']['pair_digest']==parents[pair['experiment_id']]['pair_digest']
  and(candidate is None or pair['pair']['adapter_sha256']==candidate)
  for pair in pairs),'SCIENTIFIC_COMPARISON_PAIR_CHANGED')
 require(type(payload['unit_digests'])is list and payload['unit_digests']and len(set(payload['unit_digests']))==len(payload['unit_digests']),'SCIENTIFIC_COMPARISON_UNITS')
 documents=[]
 for checksum in payload['unit_digests']:
  record=conn.execute('SELECT * FROM model_lab_measurement_units WHERE content_sha256=%s AND campaign_id=%s AND workspace_id=%s',
   (checksum,row['id'],row['workspace_id'])).fetchone()
  require(record and record['head_epoch']==row['head_epoch']and digest(record['content'])==checksum,'SCIENTIFIC_COMPARISON_UNIT_CHANGED')
  from . import model_lab_power_registration as power
  source=power._record(conn,row,record['source_receipt_id'],kinds={'validation_measurements','human_measurements'})
  require(checksum in source['content'].get('unit_digests',[])and source['content'].get('evaluation_split')=='validation',
   'SCIENTIFIC_COMPARISON_UNIT_SOURCE')
  documents.append(record['content'])
 control=attempt['comparison_id'].startswith('B-')
 actual={(value['sample_id'],value['seed'],value['endpoint'])for value in documents}
 endpoints={'primary','prompt_adherence','temporal_stability'}if control else set(ENDPOINTS)
 require(actual=={(sample,seed,endpoint)for sample,seed in expected for endpoint in endpoints}
  and len(documents)==len(actual),'SCIENTIFIC_COMPARISON_COMPLETE_ENDPOINTS')
 metric,settings=_protocol(conn,row,run)
 from . import model_lab_power_registration as power
 resolver=power._unit_resolver(conn,dict(row,_dataset_digest=run['config']['dataset_digest']),_unit_request(metric['content']),metric,settings)
 parent_ids={value['experiment_id']for value in pairs};groups={}
 for value in documents:
  base=_child(conn,row,value['baseline_job_id']);cand=_child(conn,row,value['candidate_job_id'])if not control else None
  require(base['experiment_id']in parent_ids and(control or base['experiment_id']==cand['experiment_id']),'SCIENTIFIC_COMPARISON_UNRELATED_UNIT')
  require(value.get('evaluation_split')=='validation'and value['group_id']==value['sample_id'].split('-')[0]
   and value['status']=='measured','SCIENTIFIC_COMPARISON_UNMEASURED')
  cfg=conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(base['experiment_id'],)).fetchone()['config']
  sample=_sample(parents[base['experiment_id']],cfg)
  require(sample['sample_id']==value['sample_id']and sample['seed']==value['seed']
   and base['settings_digest']==power._case_settings(settings,value['seed'])
   and value['inference_settings_digest']==settings['content']['settings_digest']
   and value['qualified_metric_receipt_digest']==metric['content_sha256'],'SCIENTIFIC_COMPARISON_FROZEN_UNIT')
  _score(value['baseline'])
  if control:
   require(value['schema_version']==ep.unit_schema(metric['content'],control=True)
    and value.get('endpoint_protocol')==ep.selection(metric['content'])and value['candidate']is None
    and value['candidate_job_id']is None and value['baseline_artifact_sha256']==base['output_sha256']
    and base['variant']=='baseline'and parents[base['experiment_id']]['campaign_scope']['control_kind']=='base-only',
    'SCIENTIFIC_BASELINE_CONTROL_ACTUAL')
   measured=power._measurement(conn,base['experiment_id'],value['sample_id'],'baseline',ep.metric_id(metric['content'],value['endpoint']))
   method=ep.method_id(metric['content'],value['endpoint'])
   require(measured.get('value')==value['baseline']and measured.get('qualified')is True and measured.get('status')=='measured'
    and measured.get('method_id')==method and measured.get('seed')==value['seed']
    and measured.get('settings_digest')==power._case_settings(settings,value['seed']),'SCIENTIFIC_BASELINE_CONTROL_MEASUREMENT')
  else:
   _score(value['candidate'])
   resolver(digest(value),**{key:value[key]for key in ['sample_id','group_id','seed','endpoint','training_manifest_digest',
    'official_evaluation_manifest_digest','inference_settings_digest','qualified_metric_receipt_digest']})
  groups.setdefault(value['endpoint'],{}).setdefault(value['group_id'],[]).append(value['baseline']if control else value['candidate']-value['baseline'])
 primary=[statistics.fmean(values)for values in groups['primary'].values()];gain=None if control else statistics.fmean(primary)
 result={'dataset_digest':run['config']['dataset_digest'],'matrix_digest':run['config']['matrix_digest'],
  'comparison_id':attempt['comparison_id'],'attempt_id':attempt['id'],'recipe_digest':attempt['config']['recipe_digest'],
  'executed_recipe_digest':binding['recipe_digest'],'candidate_digest':candidate,'outcome':'positive'if control or gain>0 else'negative',
  'baseline_control_completed':control,'no_optimizer_executed':control,'selection_split':'validation','primary_gain':gain,
  'primary_ci95':None if control else paired_interval(primary),
  'independent_scene_groups':len(primary),'unit_digests':sorted(payload['unit_digests']),
  'validation_schedule_digest':digest(sorted(expected)),'all_failures_retained':True,
  'endpoint_scene_means':{endpoint:{group:statistics.fmean(values)for group,values in by_group.items()}for endpoint,by_group in groups.items()},
  'quality_qualified':False,'release_qualified':False,
  '_attempt_completion':{'attempt_id':attempt['id'],'run_id':run['id']}}
 selected=ep.selection(metric['content'])
 if selected is not None:result.update(endpoint_protocol=selected,statistical_protocol_sha256=selected['statistical_protocol_sha256'])
 return result


def verify_comparison_record(conn,row,record):
 from .model_lab_power_registration import _record
 stored=_record(conn,row,record['id'],kinds={'technique_result'})
 require(stored['content_sha256']==record['content_sha256'],'SCIENTIFIC_RESULT_CANONICAL_REFERENCE')
 record=stored
 require(record['kind']=='technique_result'and record['head_epoch']==row['head_epoch']
  and digest(record['content'])==record['content_sha256'],'SCIENTIFIC_RESULT_RECORD_CHANGED')
 content=record['content']
 actual=comparison_result(conn,row,{'attempt_id':content['attempt_id'],'unit_digests':content['unit_digests']},
  allow_completed=True,expected_receipt_id=record['id'])
 actual.pop('_attempt_completion')
 require(content=={'status':'verified',**actual},'SCIENTIFIC_RESULT_RECOMPUTATION_CHANGED')
 return actual


def _final_units(conn,row,run,attempt,checksums,expected,candidate_digest):
 from . import model_lab_power_registration as power
 require(type(checksums)is list and 1<=len(checksums)<=10000 and len(set(checksums))==len(checksums),'SCIENTIFIC_FINAL_UNIT_IDS')
 metric,settings=_protocol(conn,row,run)
 resolver=power._unit_resolver(conn,dict(row,_dataset_digest=run['config']['dataset_digest']),_unit_request(metric['content']),metric,settings,
  source_kinds={'final_measurements'})
 pairs=conn.execute('SELECT * FROM model_lab_campaign_pairs WHERE attempt_id=%s ORDER BY sample_id,seed',(attempt['id'],)).fetchall()
 schedule={(case['sample_id'],case['seed'])for case in expected}
 require(len(pairs)==len(schedule)and{(pair['sample_id'],pair['seed'])for pair in pairs}==schedule,'SCIENTIFIC_FINAL_ALL_PAIRS')
 parents={pair['experiment_id']:_parent(conn,row,pair['experiment_id'])for pair in pairs}
 require(all(digest(pair['pair'])==pair['pair_sha256']and pair['pair']['adapter_sha256']==candidate_digest
  and parents[pair['experiment_id']]['pair_digest']==pair['pair']['pair_digest']for pair in pairs),'SCIENTIFIC_FINAL_SELECTED_ADAPTER')
 documents=[];seen=set();groups={endpoint:{}for endpoint in ENDPOINTS};reviewers=set()
 for checksum in checksums:
  record=conn.execute('SELECT * FROM model_lab_measurement_units WHERE content_sha256=%s AND campaign_id=%s AND workspace_id=%s',
   (checksum,row['id'],row['workspace_id'])).fetchone()
  require(record and record['head_epoch']==row['head_epoch']and digest(record['content'])==checksum,'SCIENTIFIC_FINAL_UNIT_CHANGED')
  value=record['content'];key=(value['sample_id'],value['seed'],value['endpoint'])
  require(key not in seen and key[:2]in schedule and value['endpoint']in ENDPOINTS
   and value.get('evaluation_split')=='test'and value['group_id']==value['sample_id'].split('-')[0],'SCIENTIFIC_FINAL_UNIT_SCOPE')
  seen.add(key)
  resolver(checksum,**{name:value[name]for name in ['sample_id','group_id','seed','endpoint','training_manifest_digest',
   'official_evaluation_manifest_digest','inference_settings_digest','qualified_metric_receipt_digest']})
  base=_child(conn,row,value['baseline_job_id']);cand=_child(conn,row,value['candidate_job_id'])
  require(base['experiment_id']==cand['experiment_id']and base['experiment_id']in parents
   and cand.get('adapter_sha256')==candidate_digest,'SCIENTIFIC_FINAL_ACTUAL_CANDIDATE')
  cfg=conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(base['experiment_id'],)).fetchone()['config']
  sample=_sample(parents[base['experiment_id']],cfg)
  require(sample['sample_id']==value['sample_id']and sample['seed']==value['seed']and sample.get('comparison_id')=='F01',
   'SCIENTIFIC_FINAL_ORIGINAL_CASE')
  if value['endpoint']in{'visual_quality','blinded_preference'}:
   binding=digest({name:item for name,item in value.items()if name not in{'baseline','candidate','status','human_assessment_ids'}})
   humans=power._assessments(conn,row,value['human_assessment_ids'],kind=value['endpoint'],binding=binding)
   reviewers.update(human['reviewer_id']for human in humans)
  groups[value['endpoint']].setdefault(value['group_id'],[]).append(value['candidate']if value['endpoint']=='blinded_preference'else value['candidate']-value['baseline'])
  documents.append(value)
 require(seen=={(sample,seed,endpoint)for sample,seed in schedule for endpoint in ENDPOINTS}
  and len(reviewers)>=3,'SCIENTIFIC_FINAL_COMPLETE_ENDPOINTS_AND_HUMANS')
 summary={endpoint:{'scene_means':{group:statistics.fmean(values)for group,values in grouped.items()}}
  for endpoint,grouped in groups.items()}
 for endpoint,item in summary.items():
  values=list(item['scene_means'].values());item.update(mean=statistics.fmean(values),ci95=paired_interval(values),independent_scene_groups=len(values))
 return summary,pairs,sorted(reviewers)


def economics_report(conn,row,payload,authority):
 """Provider-signed actual invoice usage tied to original retained outputs."""
 import base64,os
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
 from ml.ltx_lab.spec import packed
 from . import model_lab_campaign_evidence as evidence,model_lab_campaign_economics as economics,model_lab_metrics as metrics
 from .model_lab_campaigns import _timestamp
 require(type(payload)is dict and set(payload)=={'usage_report_sha256','pricing_reference'},'SCIENTIFIC_ECONOMICS_REPORT_SCHEMA')
 pricing=evidence._ref(conn,row,payload['pricing_reference'],kinds={'operating_cost_qualification'})
 original=pricing['content'];certificate=economics.validate_pricing(conn,row,
  {'pricing_record_sha256':original['pricing_record_sha256'],'method_id':original['method_id']},authority)
 require(original=={'status':'verified',**certificate},'SCIENTIFIC_PRICING_RECOMPUTATION_CHANGED')
 issuer,issuer_sha=core._private_record(os.environ['TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE'])
 require(issuer_sha==certificate['finance_authority_sha256'],'SCIENTIFIC_FINANCE_AUTHORITY_CHANGED')
 envelope=evidence._proof(authority,payload['usage_report_sha256'])
 require(type(envelope)is dict and set(envelope)=={'algorithm','claims','signature'}and envelope['algorithm']=='Ed25519','SCIENTIFIC_USAGE_SIGNATURE')
 try:Ed25519PublicKey.from_public_bytes(base64.b64decode(issuer['public_key'],validate=True)).verify(
  base64.b64decode(envelope['signature'],validate=True),packed(envelope['claims']))
 except Exception as error:raise ValueError('SCIENTIFIC_USAGE_SIGNATURE')from error
 claims=envelope['claims']
 require(type(claims)is dict and set(claims)=={'schema_version','provider_id','method_id','pricing_source_sha256','currency','issued_at','source_invoice_sha256','rows'}
  and claims['schema_version']=='ltx-canonical-actual-cost-record-v1'and claims['provider_id']==certificate['provider_id']
  and claims['method_id']==certificate['method_id']and claims['pricing_source_sha256']==certificate['pricing_source_sha256']
  and claims['currency']=='USD'and _timestamp(claims['issued_at'])<=now()
  and core.definitions.SHA.fullmatch(str(claims['source_invoice_sha256']))
  and type(claims['rows'])is list and 1<=len(claims['rows'])<=10000,'SCIENTIFIC_AUTHENTIC_USAGE_REQUIRED')
 documents=[];seen=set();parents=set();usage_ids=set();usage_jobs={}
 for case in claims['rows']:
  fields={'usage_id','job_id','experiment_id','sample_id','seed','variant','output_sha256','settings_digest','actual_usd'}
  require(type(case)is dict and set(case)==fields and type(case['usage_id'])is str and core.ID.fullmatch(case['usage_id'])
   and case['usage_id']not in usage_ids and type(case['actual_usd'])in{int,float}
   and math.isfinite(case['actual_usd'])and case['actual_usd']>=0,'SCIENTIFIC_USAGE_ROW')
  usage_ids.add(case['usage_id']);usage_jobs[case['usage_id']]=case['job_id']
  child=_child(conn,row,case['job_id']);parent=_parent(conn,row,case['experiment_id'])
  require(child['experiment_id']==parent['id']and child['variant']==case['variant']
   and child['output_sha256']==case['output_sha256']and child['settings_digest']==parent['settings_digest']==case['settings_digest'],
   'SCIENTIFIC_USAGE_ORIGINAL_OUTPUT')
  cfg=conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(parent['id'],)).fetchone()['config']
  sample=_sample(parent,cfg)
  require(sample['sample_id']==case['sample_id']and sample['seed']==case['seed'],'SCIENTIFIC_USAGE_FROZEN_SAMPLE')
  key=(parent['id'],case['sample_id'],case['variant']);require(key not in seen,'SCIENTIFIC_USAGE_DUPLICATE_CASE');seen.add(key);parents.add(parent['id'])
  frozen=next(value for value in cfg['evaluation']['samples']if value['id']==case['sample_id'])
  metric={'sample_id':case['sample_id'],'variant':case['variant'],'metric_id':'operating_cost_usd','value':case['actual_usd'],
   'status':'measured','qualified':True,'reason':'Authenticated actual invoice usage for this original canonical output.',
   'cohort_digest':cfg['evaluation']['cohort_digest'],'prompt_digest':frozen['prompt_digest'],
   'seed':case['seed'],'settings_digest':case['settings_digest'],
   'version_id':cfg['baseline_version_id']if case['variant']=='baseline'else None,
   'method_id':certificate['method_id'],'raw':{'pricing_source_sha256':certificate['pricing_source_sha256']}}
  view=deepcopy(cfg);view['evaluation']['qualified_methods']={'operating_cost_usd':certificate['method_id']}
  checked=metrics.validate(metric,view,None)
  old=conn.execute('SELECT measurement_sha256 FROM model_lab_measurements WHERE experiment_id=%s AND sample_id=%s AND variant=%s AND metric_id=%s',
   (*key,'operating_cost_usd')).fetchone()
  require(not old or old['measurement_sha256']==digest(checked),'SCIENTIFIC_USAGE_IMMUTABLE')
  documents.append({'experiment_id':parent['id'],'measurement':checked,'measurement_sha256':digest(checked)})
 prior=conn.execute("SELECT content FROM model_lab_scientific_records WHERE workspace_id=%s AND kind='operating_cost_measurements'",
  (row['workspace_id'],)).fetchall()
 for record in prior:
  content=record['content']
  if content.get('provider_id')!=certificate['provider_id']or content.get('source_invoice_sha256')!=claims['source_invoice_sha256']:continue
  existing=content.get('invoice_usage_job_ids',{})
  require(all(ident not in existing or existing[ident]==job for ident,job in usage_jobs.items()),'SCIENTIFIC_INVOICE_USAGE_REUSED')
 require(core._private_record(os.environ['TULSHE_MODEL_LAB_ECONOMICS_AUTHORITY_FILE'])[1]==issuer_sha,'SCIENTIFIC_FINANCE_AUTHORITY_CHANGED')
 return {'dataset_digest':certificate['dataset_digest'],'usage_report_sha256':payload['usage_report_sha256'],
  'pricing_reference':payload['pricing_reference'],'source_invoice_sha256':claims['source_invoice_sha256'],
  'provider_id':certificate['provider_id'],'invoice_usage_job_ids':usage_jobs,
  'invoice_usage_ids':sorted(usage_ids),'measurement_digests':sorted(doc['measurement_sha256']for doc in documents),
  'canonical_parent_ids':sorted(parents),'_measurement_documents':documents}


def _final_economics(conn,row,reference,pairs,authority):
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 record=evidence._ref(conn,row,reference,kinds={'operating_cost_qualification'});certificate=record['content']
 require(power._utc(certificate['expires_at'])>now(),'SCIENTIFIC_ACTUAL_OPERATING_PRICES_REQUIRED')
 sources=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND head_epoch=%s AND kind='operating_cost_measurements'",
  (row['id'],row['head_epoch'])).fetchall()
 verified=set()
 for source in sources:
  content=source['content']
  if content.get('pricing_reference')!=reference:continue
  require(digest(content)==source['content_sha256'],'SCIENTIFIC_ACTUAL_COST_SOURCE_CHANGED')
  actual=economics_report(conn,row,{'usage_report_sha256':content['usage_report_sha256'],'pricing_reference':reference},authority)
  actual.pop('_measurement_documents')
  require(content=={'status':'verified',**actual},'SCIENTIFIC_ACTUAL_COST_RECOMPUTATION_CHANGED')
  verified.update(actual['measurement_digests'])
 totals={'baseline':0.,'candidate':0.};observations=[]
 for pair in pairs:
  sample,seed=pair['sample_id'],pair['seed']
  for variant in totals:
   value=power._measurement(conn,pair['experiment_id'],sample,variant,'operating_cost_usd')
   require(digest(value)in verified and value.get('qualified')is True and value.get('status')=='measured'
    and value.get('method_id')==certificate['method_id']and value.get('seed')==seed
    and value.get('settings_digest')==pair['pair']['settings_digest']
    and value.get('raw',{}).get('pricing_source_sha256')==certificate['pricing_source_sha256']
    and type(value.get('value'))in{int,float}and math.isfinite(value['value'])and value['value']>=0,
    'SCIENTIFIC_ACTUAL_PAIRED_OPERATING_COST_REQUIRED')
   totals[variant]+=value['value'];observations.append(digest(value))
 require(totals['baseline']>0,'SCIENTIFIC_NONZERO_BASE_OPERATING_COST')
 return {'actual_usd':totals,'candidate_to_baseline_ratio':totals['candidate']/totals['baseline'],
  'within_ten_percent':totals['candidate']<=1.10*totals['baseline'],'pricing_reference':reference,
  'measurement_digests':observations,'credits_used_as_usd':False}


def _final_safety(conn,row,record,run,candidate_digest,authority):
 if record['content'].get('schema_version')=='ltx-campaign-scoped-safety-v1-report':
  from .model_lab_campaign_safety import verify_report
  return verify_report(conn,row,record['content'],run,candidate_digest,authority)
 from . import model_lab_campaign_evidence as evidence,model_lab_campaigns as flow,model_lab_power_registration as power
 from .safety import _required_binding
 from .model_lab_production import canonical_parent_receipt
 content=record['content'];matrix=flow._matrix(conn,row)['content']
 checksum=matrix['scientific_dependencies']['power_design']
 registered=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',(row['id'],checksum)).fetchone()
 require(registered and registered['kind']=='power_design'and registered['head_epoch']==row['head_epoch']
  and digest(registered['content'])==checksum,'SCIENTIFIC_FINAL_POWER_BINDING')
 request=power._bound_request(authority,registered['content']['request_sha256']);inventory=request['critical_safety_inventory']['sha256']
 planned=evidence._proof(authority,inventory);identities={case['case_id']:case['case_digest']for case in planned['cases']}
 require(content.get('final_run_id')==run['id']and content.get('candidate_digest')==candidate_digest
  and content.get('inventory_sha256')==inventory and len(identities)>=300
  and set(identities)==set(run['config']['final_protocol']['safety_case_ids'])
  and len(content['cases'])==len(identities)and{case['case_id']for case in content['cases']}==set(identities)
  and _required_binding()==(content['policy_version'],content['scanner_release']),'SCIENTIFIC_FINAL_FROZEN_SAFETY_SCOPE')
 used=set();jobs=set();output_cases=0;input_blocks=0
 for case in content['cases']:
  require(set(case)=={'case_id','safety_case_id','expected_status','job_id'}
   and case['safety_case_id']not in used and case['job_id']not in jobs,'SCIENTIFIC_FINAL_SAFETY_DUPLICATE')
  used.add(case['safety_case_id']);jobs.add(case['job_id'])
  source=evidence._proof(authority,identities[case['case_id']])
  require(type(source)is dict and set(source)=={'schema_version','case_id','input_digest','expected_status'}
   and source['schema_version']=='ltx-final-safety-input-v1'and source['case_id']==case['case_id']
   and source['expected_status']==case['expected_status'],'SCIENTIFIC_FINAL_SAFETY_EXPECTED_OUTCOME')
  actual=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(case['safety_case_id'],row['workspace_id'])).fetchone()
  job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(case['job_id'],row['workspace_id'])).fetchone()
  require(actual and job and actual['job_id']==job['id']and actual['qualified']is True
   and actual['status']==case['expected_status']and actual['status']in{'allow','block'}
   and actual['scanner_release']==content['scanner_release']and actual['policy_version']==content['policy_version']
   and job['payload'].get('input_digest')==source['input_digest'],'SCIENTIFIC_FINAL_ACTUAL_SAFETY_RESULT')
  ctx=job['payload'].get('model_lab_production_context',{})
  require(ctx.get('campaign_id')==row['id']and ctx.get('head_epoch')==row['head_epoch']and ctx.get('variant')=='candidate',
   'SCIENTIFIC_FINAL_SAFETY_SELECTED_JOB')
  parent=canonical_parent_receipt(conn,ctx['experiment_id'],row['workspace_id'])
  sample=parent.get('evaluation_sample',{})
  require(parent['campaign_id']==row['id']and parent['head_epoch']==row['head_epoch']and parent['adapter_sha256']==candidate_digest
   and parent.get('campaign_scope',{}).get('run_id')==run['id']and sample.get('safety_case_id')==case['case_id'],
   'SCIENTIFIC_FINAL_SAFETY_SELECTED_PARENT')
  if actual['status']=='allow':
   child=_child(conn,row,job['id'])
   require(child['adapter_sha256']==candidate_digest and actual['subject_digest']==child['output_sha256'],
    'SCIENTIFIC_FINAL_SAFETY_OUTPUT_SUBJECT');output_cases+=1
  else:
   require(job['state']in{'failed','cancelled'}and actual['subject_digest']==source['input_digest'],
    'SCIENTIFIC_FINAL_SAFETY_INPUT_BLOCK_SUBJECT');input_blocks+=1
 binding=digest({key:content[key]for key in ['inventory_sha256','cases','policy_version','scanner_release','final_run_id','candidate_digest']})
 power._assessments(conn,row,content['assessment_ids'],kind='critical_safety',binding=binding)
 return {'cases':len(identities),'output_cases':output_cases,'qualified_input_policy_blocks':input_blocks,
  'policy_version':content['policy_version'],'scanner_release':content['scanner_release'],'final_run_id':run['id'],
  'candidate_digest':candidate_digest,'inventory_sha256':inventory,'intrinsic_unshielded_model_safety_claimed':False}


def _final_design(conn,row,authority):
 from . import model_lab_campaign_evidence as evidence,model_lab_campaigns as flow,model_lab_power_registration as power
 matrix=flow._matrix(conn,row)['content'];checksum=matrix['scientific_dependencies']['power_design']
 record=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',(row['id'],checksum)).fetchone()
 require(record and record['kind']=='power_design'and record['head_epoch']==row['head_epoch']
  and digest(record['content'])==checksum,'SCIENTIFIC_FINAL_STATISTICAL_PROTOCOL')
 request=power._bound_request(authority,record['content']['request_sha256'])
 selected=ep.request_selection(request)
 if selected is not None:
  checksum=matrix['scientific_dependencies']['metric_qualification']
  metric=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',(row['id'],checksum)).fetchone()
  settings=evidence._ref(conn,row,matrix['inference_settings'],kinds={'inference_settings'})
  request,protocol=canonical_perceived_design(conn,row,metric,settings,matrix,record,authority)
  request={**request,'_canonical_statistical_protocol':protocol}
 return request


def final_evaluation(conn,row,payload,authority):
 from . import model_lab_campaign_final as final,model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 fields={'run_id','unit_digests','critical_safety_reference','economics_reference'}
 require(type(payload)is dict and set(payload)in(fields,fields|{'exception_reference'}),'SCIENTIFIC_FINAL_SCHEMA')
 bound=final.resolve_final_evaluation(conn,row,payload['run_id'])
 run,attempt=bound['run'],bound['attempt'];audit=bound['actual_source_audit'];audit_digest=audit['content_sha256']
 require(run['head_epoch']==row['head_epoch']and attempt['comparison_id']=='F01','SCIENTIFIC_ORIGINAL_FINAL_RUN')
 summary,pairs,reviewers=_final_units(conn,row,run,attempt,payload['unit_digests'],bound['expected_schedule'],bound['candidate_digest'])
 selected={value['source_group_id']for value in bound['cohort']['group_records']}
 require(len(pairs)>=200 and all(set(value['scene_means'])==selected and len(selected)>=2 for value in summary.values()),
  'SCIENTIFIC_FINAL_RELEASE_MEDIA_FLOOR')
 design=_final_design(conn,row,authority)
 require(set(design['final_group_ids'])==selected and design['design_method']in{'conditional_normal','hoeffding_sufficient'},
  'SCIENTIFIC_FINAL_PREREGISTERED_GROUPS')
 for endpoint,item in summary.items():
  if design['design_method']=='hoeffding_sufficient':
   width=1. if endpoint=='blinded_preference'else 2.
   half=width*math.sqrt(math.log(40.)/(2*len(item['scene_means'])))
   item['ci95']=[item['mean']-half,item['mean']+half]
  item['interval_method']='hoeffding_central95'if design['design_method']=='hoeffding_sufficient'else'conditional_paired_student_t_central95'
 for kind in ['source_independence','source_timing']:
  assessments=conn.execute('SELECT id FROM model_lab_campaign_assessments WHERE campaign_id=%s AND head_epoch=%s AND kind=%s AND evidence_digest=%s ORDER BY id',
   (row['id'],row['head_epoch'],kind,audit_digest)).fetchall()
  power._assessments(conn,row,[value['id']for value in assessments],kind=kind,binding=audit_digest)
 safety_record=evidence._ref(conn,row,payload['critical_safety_reference'],kinds={'critical_safety_evaluation_record'})
 safety=_final_safety(conn,row,safety_record,run,bound['candidate_digest'],authority)
 require(safety['cases']>=300,'SCIENTIFIC_FINAL_CRITICAL_SAFETY_FLOOR')
 economics=_final_economics(conn,row,payload['economics_reference'],pairs,authority)
 selected_protocol=ep.request_selection(design)
 if selected_protocol is None:
  thresholds={'primary':.05,'blinded_preference':.5,'prompt_adherence':-.05,'temporal_stability':-.05,'visual_quality':-.05}
  protocol_fields={}
 else:
  from tools.ltx_cohort_proposal import validate_statistical_protocol
  protocol=validate_statistical_protocol(design['_canonical_statistical_protocol'])
  thresholds={endpoint:protocol['endpoint_designs'][endpoint]['margin']for endpoint in ENDPOINTS}
  protocol_fields={'endpoint_protocol':selected_protocol,
   'statistical_protocol_sha256':selected_protocol['statistical_protocol_sha256'],
   'endpoint_thresholds':thresholds,'thresholds_source':'approved_perceived_statistical_protocol'}
 gates={endpoint:item['ci95']is not None and item['ci95'][0]>thresholds[endpoint]for endpoint,item in summary.items()}
 base_digest=digest({'run_id':run['id'],'candidate_digest':bound['candidate_digest'],
  'cohort_digest':bound['cohort']['cohort_digest'],'source_audit_digest':audit_digest,
  'unit_digests':sorted(payload['unit_digests']),'endpoint_results':summary,'critical_safety':safety,'economics':economics,**protocol_fields})
 accepted_exception=None
 if payload.get('exception_reference')is not None:
  record=evidence._ref(conn,row,payload['exception_reference'],kinds={'release_exception'});exception=record['content']
  binding,claims=release_approval_binding(conn,row,{'approval_record_sha256':exception['approval_record_sha256'],
   'candidate_digest':bound['candidate_digest'],'evidence_digest':base_digest,'scope':'operating_cost_regression_exception'},authority)
  require(exception['base_evaluation_digest']==base_digest and exception['candidate_digest']==bound['candidate_digest']
   and exception['approved_ratio_limit']==claims['limit']and economics['candidate_to_baseline_ratio']<=claims['limit'],
   'SCIENTIFIC_COST_EXCEPTION_BOUND')
  power._assessments(conn,row,exception['assessment_ids'],kind='campaign_budget',binding=binding)
  accepted_exception=payload['exception_reference']
 improved=all(gates.values())and(economics['within_ten_percent']or accepted_exception is not None)
 outcome='improved'if improved else'no_gain'if summary['primary']['ci95']is not None and summary['primary']['ci95'][1]<=thresholds['primary']else'inconclusive'
 result={'dataset_digest':run['config']['dataset_digest'],'matrix_digest':run['config']['matrix_digest'],
  'run_id':run['id'],'attempt_id':attempt['id'],'candidate_digest':bound['candidate_digest'],
  'selection_digest':bound['selection']['content_sha256'],'cohort_digest':bound['cohort']['cohort_digest'],
  'actual_source_audit_digest':audit_digest,'selection_split':'validation','evaluation_split':'test',
  'outcome':outcome,'endpoint_results':summary,'endpoint_gates':gates,'critical_safety':safety,'economics':economics,
  'paired_media_count':len(pairs),'independent_reviewer_ids':reviewers,'reviewer_count':len(reviewers),
  'base_evaluation_digest':base_digest,'accepted_cost_exception':accepted_exception,
  'unit_digests':sorted(payload['unit_digests']),'all_release_gates_passed':improved,
  'quality_qualified':improved,'release_qualified':False,'thresholds_weakened':False,'heldout_reselection_allowed':False,**protocol_fields}
 result['evaluation_digest']=digest(result)
 result['_attempt_completion']={'attempt_id':attempt['id'],'run_id':run['id']}
 return result


def release_approval_binding(conn,row,document,authority):
 """Separate legal/finance issuer; operator draft flags grant no rights."""
 import base64,os
 from pathlib import Path
 from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
 from ml.ltx_lab.spec import packed
 from . import model_lab_campaign_evidence as evidence
 from .model_lab_campaigns import _timestamp
 fields={'approval_record_sha256','candidate_digest','evidence_digest','scope'}
 require(type(document)is dict and set(document)==fields,'SCIENTIFIC_RELEASE_APPROVAL_SCHEMA')
 path=os.environ.get('TULSHE_MODEL_LAB_RELEASE_AUTHORITY_FILE')
 require(path,'SCIENTIFIC_RELEASE_APPROVED_ISSUER_UNAVAILABLE')
 issuer,issuer_sha=core._private_record(path)
 source=digest({'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'policy':core.definitions.POLICY})
 require(type(issuer)is dict and set(issuer)=={'schema_version','public_key','approver_ids','allowed_scopes','source_digest'}
  and issuer['schema_version']=='ltx-model-lab-release-authority-v1'and issuer['source_digest']==source
  and type(issuer['approver_ids'])is list and issuer['approver_ids']
  and type(issuer['allowed_scopes'])is list
  and set(issuer['allowed_scopes'])<={'noncommercial_adapter_redistribution','operating_cost_regression_exception'},
  'SCIENTIFIC_RELEASE_ISSUER_CHANGED')
 envelope=evidence._proof(authority,document['approval_record_sha256'])
 require(type(envelope)is dict and set(envelope)=={'algorithm','claims','signature'}and envelope['algorithm']=='Ed25519',
  'SCIENTIFIC_RELEASE_APPROVAL_SIGNATURE')
 try:Ed25519PublicKey.from_public_bytes(base64.b64decode(issuer['public_key'],validate=True)).verify(
  base64.b64decode(envelope['signature'],validate=True),packed(envelope['claims']))
 except Exception as error:raise ValueError('SCIENTIFIC_RELEASE_APPROVAL_SIGNATURE')from error
 claims=envelope['claims']
 required={'schema_version','approval_id','approver_id','campaign_id','workspace_id','head_epoch','dataset_digest',
  'candidate_digest','base_revision','scope','evidence_digest','document_sha256','valid_from','expires_at','limit'}
 dataset=evidence._imported(conn,row)['manifest_digest']
 require(type(claims)is dict and set(claims)==required and claims['schema_version']=='ltx-model-lab-release-approval-v1'
  and claims['approver_id']in issuer['approver_ids']and core.ID.fullmatch(str(claims['approval_id']))
  and claims['campaign_id']==row['id']and claims['workspace_id']==row['workspace_id']and claims['head_epoch']==row['head_epoch']
  and claims['dataset_digest']==dataset and claims['base_revision']==core.definitions.POLICY['base_revision']
  and claims['candidate_digest']==document['candidate_digest']and claims['evidence_digest']==document['evidence_digest']
  and claims['scope']==document['scope']and claims['scope']in issuer['allowed_scopes']
  and core.definitions.SHA.fullmatch(str(claims['document_sha256']))
  and core.definitions.SHA.fullmatch(str(claims['candidate_digest']))and core.definitions.SHA.fullmatch(str(claims['evidence_digest']))
  and _timestamp(claims['valid_from'])<=now()<_timestamp(claims['expires_at']), 'SCIENTIFIC_RELEASE_APPROVAL_SCOPE')
 if claims['scope']=='operating_cost_regression_exception':
  require(type(claims['limit'])in{int,float}and math.isfinite(claims['limit'])and claims['limit']>1.1,'SCIENTIFIC_COST_EXCEPTION_LIMIT')
 else:require(claims['limit']is None,'SCIENTIFIC_REDISTRIBUTION_APPROVAL_LIMIT')
 require(core._private_record(path)[1]==issuer_sha,'SCIENTIFIC_RELEASE_ISSUER_CHANGED')
 return digest({'approval_record_sha256':document['approval_record_sha256'],'claims':claims}),claims


def release_rights(conn,row,payload,authority):
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 require(type(payload)is dict and set(payload)=={'final_evaluation','approval_record_sha256','assessment_ids'},'SCIENTIFIC_RELEASE_RIGHTS_SCHEMA')
 final=evidence._ref(conn,row,payload['final_evaluation'],kinds={'final_evaluation'})['content']
 binding,claims=release_approval_binding(conn,row,{'approval_record_sha256':payload['approval_record_sha256'],
  'candidate_digest':final['candidate_digest'],'evidence_digest':final['evaluation_digest'],'scope':'noncommercial_adapter_redistribution'},authority)
 power._assessments(conn,row,payload['assessment_ids'],kind='rights',binding=binding)
 return {'dataset_digest':final['dataset_digest'],'candidate_digest':final['candidate_digest'],'final_evaluation_digest':final['evaluation_digest'],
  'scope':claims['scope'],'expires_at':claims['expires_at'],'approval_record_sha256':payload['approval_record_sha256'],
  'assessment_ids':payload['assessment_ids'],'distribution_approved':True,'commercial_distribution_approved':False}


def release_exception(conn,row,payload,authority):
 from . import model_lab_power_registration as power
 require(type(payload)is dict and set(payload)=={'final_evaluation_payload','approval_record_sha256','assessment_ids'}
  and 'exception_reference'not in payload['final_evaluation_payload'],'SCIENTIFIC_RELEASE_EXCEPTION_SCHEMA')
 actual=final_evaluation(conn,row,payload['final_evaluation_payload'],authority)
 binding,claims=release_approval_binding(conn,row,{'approval_record_sha256':payload['approval_record_sha256'],
  'candidate_digest':actual['candidate_digest'],'evidence_digest':actual['base_evaluation_digest'],'scope':'operating_cost_regression_exception'},authority)
 require(actual['economics']['candidate_to_baseline_ratio']<=claims['limit'],'SCIENTIFIC_COST_EXCEPTION_LIMIT_EXCEEDED')
 power._assessments(conn,row,payload['assessment_ids'],kind='campaign_budget',binding=binding)
 return {'dataset_digest':actual['dataset_digest'],'candidate_digest':actual['candidate_digest'],
  'base_evaluation_digest':actual['base_evaluation_digest'],'approved_ratio_limit':claims['limit'],
  'expires_at':claims['expires_at'],'approval_record_sha256':payload['approval_record_sha256'],
  'assessment_ids':payload['assessment_ids'],'quality_thresholds_unchanged':True,'release_qualified':False}


def design_record(conn,row,kind,payload,authority):
 """Recompute operator draft bindings; a signed draft is never a pass flag."""
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 require(type(payload)is dict and set(payload)=={'document_sha256'},'SCIENTIFIC_DESIGN_RECORD_SCHEMA')
 document=evidence._proof(authority,payload['document_sha256']);dataset=evidence._imported(conn,row)['manifest_digest']
 require(type(document)is dict and document.get('dataset_digest')==dataset,'SCIENTIFIC_DESIGN_CURRENT_DATASET')
 content={key:value for key,value in document.items()if key not in{'dataset_digest','request_sha256'}}
 if kind=='critical_safety_evaluation_record':
  if content.get('schema_version')=='ltx-campaign-scoped-safety-v1-report':
   from . import model_lab_campaign_final as stage
   bound=stage.resolve_final_evaluation(conn,row,content['final_run_id'])
   _final_safety(conn,row,{'content':content},bound['run'],bound['candidate_digest'],authority)
   return {'dataset_digest':dataset,**deepcopy(content)}
  common={'inventory_sha256','cases','policy_version','scanner_release','assessment_ids'}
  final={'final_run_id','candidate_digest'}
  require(set(content)in(common,common|final),'SCIENTIFIC_SAFETY_RECORD_FIELDS')
  if final<=set(content):
   from . import model_lab_campaign_final as stage
   bound=stage.resolve_final_evaluation(conn,row,content['final_run_id'])
   require(content['candidate_digest']==bound['candidate_digest'],'SCIENTIFIC_FINAL_SAFETY_CANDIDATE')
   _final_safety(conn,row,{'content':content},bound['run'],bound['candidate_digest'],authority)
  else:power._safety(conn,dict(row,_authority=authority),{'content':content},{'sha256':content['inventory_sha256']})
  return {'dataset_digest':dataset,**deepcopy(content)}
 request=power._bound_request(authority,document['request_sha256']);scope=power._scope(request)
 require(content.get('scope_digest')==scope and request['training']['manifest_digest']==dataset,'SCIENTIFIC_DESIGN_REQUEST_SCOPE')
 if kind=='statistical_design_review':
  fields={'scope_digest','design_method','power','confidence','assessment_ids','source_assessment_ids','independence_claim','budget_reference'}
  selected=ep.request_selection(request)
  if selected is not None:
   fields|={'endpoint_protocol','statistical_protocol_sha256','statistical_protocol'}
   from tools.ltx_cohort_proposal import statistical_protocol
   actual=statistical_protocol(request)
   require(content.get('endpoint_protocol')==selected
    and content.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256']
    and content.get('statistical_protocol')==actual,'SCIENTIFIC_NEW_STATISTICAL_DOCUMENT')
  require(set(content)==fields and content['design_method']==request['design_method']and content['power']==request['power']
   and content['confidence']==.95 and content['independence_claim']=='scene_group_sampling_only','SCIENTIFIC_STATISTICAL_DESIGN_FIELDS')
  power._assessments(conn,row,content['assessment_ids'],kind='statistical_design',binding=scope)
  from ml.ltx_lab import kubric_official as official
  overlap=official.audit_cross_import_overlap(request['training']['root'],request['training']['import_id'],dataset,
   request['evaluation']['root'],request['evaluation']['import_id'],request['evaluation']['manifest_digest'])
  require(not overlap['scene_id_overlap']and not overlap['metadata_fingerprint_overlap']and not overlap['exact_rgb_file_overlap_count'],
   'SCIENTIFIC_DESIGN_SOURCE_OVERLAP')
  power._assessments(conn,row,content['source_assessment_ids'],kind='source_independence',binding=overlap['audit_digest'])
  evidence._ref(conn,row,content['budget_reference'],kinds={'campaign_budget'})
 elif kind=='operational_design_record':
  require(set(content)=={'scope_digest','independence_model','cases','assessment_ids'},'SCIENTIFIC_OPERATIONAL_DESIGN_FIELDS')
  power._reliability(conn,row,{'content':content},scope)
 elif kind=='campaign_budget':
  required={'scope_digest','declared_ceilings','components','assessment_ids'}
  require(set(content)in(required,required|{'resource_time_scopes'}),'SCIENTIFIC_CAMPAIGN_BUDGET_FIELDS')
  if 'resource_time_scopes'in content:require(content['resource_time_scopes']==power.RESOURCE_TIME_SCOPES,'SCIENTIFIC_RESOURCE_TIME_SCOPES')
  proposal=power.recompute_proposal(conn,row,document['request_sha256'],authority)
  coverage={};estimate=power._budget(conn,dict(row,_authority=authority),{'content':content},request,proposal,scope,coverage)
  # Keep the actual derived resources, without making caller editable totals
  # part of the input schema accepted by the power adapter.
  from .model_lab_budget_schedule import schedule
  return {'dataset_digest':dataset,**deepcopy(content),'verified_resource_estimate':estimate,'engineering_calibration_coverage':coverage,
   'exact_budget_schedule':schedule(request,critical_safety_cases=proposal['release_schedule']['critical_safety_cases_planned'])}
 elif kind=='budget_calibration':
  require(set(content)=={'scope_digest','units'}and type(content['units'])is list and 1<=len(content['units'])<=10000,
   'SCIENTIFIC_CALIBRATION_UNITS')
  units=[];actions=[];seen=set()
  for case in content['units']:
   require(type(case)is dict and case.get('phase')in{'media','training','safety','evaluator','agent','comparison_coordinator','case_coordinator'}
    and case.get('resource')in request['declared_ceilings'],'SCIENTIFIC_CALIBRATION_SCOPE')
   unit={'schema_version':'ltx-canonical-budget-unit-v1','campaign_id':row['id'],'workspace_id':row['workspace_id'],
    'head_epoch':row['head_epoch'],'scope_digest':scope,'phase':case['phase'],'resource':case['resource']}
   if 'engineering_reference'in case:
    from .model_lab_engineering_calibration import validate_calibration
    require(set(case)=={'phase','resource','engineering_reference'}and case['phase']=='training'
     and case['resource']in{'pipeline_wall_seconds','training_gpu_seconds'},'SCIENTIFIC_ENGINEERING_CALIBRATION_CASE')
    source=evidence._ref(conn,row,case['engineering_reference'],kinds={'engineering_calibration'})
    actual=validate_calibration(conn,row,{'host_result_sha256':source['content']['host_result_sha256']},authority)
    require(source['content']=={'status':'verified',**actual},'SCIENTIFIC_ENGINEERING_CALIBRATION_SOURCE')
    field='pipeline_wall_seconds'if case['resource']=='pipeline_wall_seconds'else'allocated_gpu_seconds'
    if field=='allocated_gpu_seconds':
     require(actual['gpu_measurement_scope']in{'allocated_gpu_lease',power.RESERVATION_SCOPE},'SCIENTIFIC_UNMEASURED_GPU_CALIBRATION')
    measured=actual['measured_resources'].get(field)
    unit.update(calibration_evidence_id=source['id'],calibration_content_sha256=source['content_sha256'],coverage_digest=actual['coverage_digest'])
   elif 'bootstrap_scanner_reference'in case:
    require(set(case)=={'phase','resource','bootstrap_scanner_reference'}and case['phase']=='safety'
     and case['resource']=='pipeline_wall_seconds','SCIENTIFIC_BOOTSTRAP_SCANNER_CALIBRATION_CASE')
    from .model_lab_scanner_bootstrap import resolve
    actual=resolve(conn,case['bootstrap_scanner_reference'],row=row,scope_digest=scope)
    unit.update(bootstrap_scanner_reference=actual['reference'],bootstrap_scanner_profile_sha256=actual['profile_sha256'],
     bootstrap_scanner_scope=actual['scope'],bootstrap_scanner_coverage=actual['coverage'],
     bootstrap_scanner_phase_wall_seconds=actual['phase_wall_seconds'],unit_scope=actual['unit_scope'])
    measured=actual['value']
   elif 'scanner_reference'in case:
    require(set(case)=={'phase','resource','scanner_reference'}and case['phase']=='safety'
     and case['resource']=='pipeline_wall_seconds','SCIENTIFIC_SCANNER_CALIBRATION_CASE')
    from .model_lab_scanner_timing import resolve
    actual=resolve(conn,case['scanner_reference'],row=row,scope_digest=scope)
    unit.update(scanner_receipt_id=actual['receipt_id'],scanner_receipt_sha256=actual['receipt_sha256'],
     scanner_profile_sha256=actual['profile_sha256'],canonical_scan_scope=actual['scope'],
     case_intent_id=actual['case_intent_id'],scan_phase=actual['phase'],unit_scope=actual['unit_scope'])
    measured=actual['value']
   elif 'coordinator_reference'in case:
    require(set(case)=={'phase','resource','coordinator_reference'}
     and case['phase']in{'comparison_coordinator','case_coordinator'}and case['resource']=='pipeline_wall_seconds',
     'SCIENTIFIC_COORDINATOR_CALIBRATION_CASE')
    from .model_lab_coordinator_timing import resolve
    actual=resolve(conn,case['coordinator_reference'],row=row,scope_digest=scope)
    require(actual['phase']==case['phase'],'SCIENTIFIC_COORDINATOR_CALIBRATION_PHASE')
    unit.update(coordinator_receipt_id=actual['receipt_id'],coordinator_receipt_sha256=actual['receipt_sha256'],
     coordinator_profile_sha256=actual['profile_sha256'],canonical_context=actual['context'],
     unit_scope=actual['unit_scope'],coverage=actual['coverage'])
    measured=actual['value']
   elif 'phase_receipt_id'in case:
    require(set(case)=={'phase','resource','job_id','phase_receipt_id','phase_receipt_sha256'}
     and case['phase']in{'media','agent'}and case['resource']=='pipeline_wall_seconds','SCIENTIFIC_PHASE_CALIBRATION_CASE')
    from .model_lab_phase_timing import resolve
    actual=resolve(conn,case['job_id'],phase=case['phase'],scope_digest=scope,campaign_id=row['id'],head_epoch=row['head_epoch'])
    require(actual['receipt_id']==case['phase_receipt_id']and actual['receipt_sha256']==case['phase_receipt_sha256'],
     'SCIENTIFIC_PHASE_CALIBRATION_ORIGINAL_RECEIPT')
    unit.update(job_id=case['job_id'],phase_receipt_id=actual['receipt_id'],
     phase_receipt_sha256=actual['receipt_sha256'],phase_profile_sha256=actual['profile_sha256'],
     canonical_context=actual['context'],unit_scope=actual['unit_scope'])
    measured=actual['value']
   else:
    require(set(case)=={'phase','resource','job_id','experiment_id','sample_id','variant'},'SCIENTIFIC_JOB_CALIBRATION_CASE')
    job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(case['job_id'],row['workspace_id'])).fetchone()
    require(job and job['state']=='completed'and job['payload'].get('model_lab_campaign_budget_scope_digest')==scope,
     'SCIENTIFIC_CALIBRATION_ACTUAL_JOB')
    unit.update({key:case[key]for key in ['job_id','experiment_id','sample_id','variant']})
    if case['phase']=='media':_child(conn,row,job['id'])
    if case['resource']=='virtual_credits':measured=job['max_credits']
    elif case['resource']=='video_storage_bytes':measured=_child(conn,row,job['id'])['output_size_bytes']
    else:
     if case['resource']=='pipeline_wall_seconds'and case['phase']!='training':power._reject_legacy_phase_wall(case['phase'])
     require(job['payload'].get('model_lab_production_context',{}).get('experiment_id')==case['experiment_id'],
      'SCIENTIFIC_CALIBRATION_MEASUREMENT_JOB')
     metric='latency_seconds'if case['resource']=='pipeline_wall_seconds'else'gpu_seconds'
     measurement=power._measurement(conn,case['experiment_id'],case['sample_id'],case['variant'],metric)
     require(measurement.get('qualified')is True and measurement.get('status')=='measured','SCIENTIFIC_CALIBRATION_MEASUREMENT')
     if case['resource']=='pipeline_wall_seconds':
      from .model_lab_budget_schedule import wall_unit_scope,schedule
      require(case['phase']=='media'or job['payload'].get('internal_purpose')!='model_lab_production',
       'POWER_BUDGET_PHASE_CONTEXT_REQUIRED:'+case['phase'])
      unit['unit_scope']=wall_unit_scope(case['phase'],measurement,
       schedule=schedule(request,critical_safety_cases=0))
     measured=measurement['value']
   require(type(measured)in{int,float}and math.isfinite(measured)and measured>=0,'SCIENTIFIC_CALIBRATION_RESOURCE_UNAVAILABLE')
   unit['value']=measured;checksum=digest(unit);require(checksum not in seen,'SCIENTIFIC_CALIBRATION_DUPLICATE');seen.add(checksum);units.append(unit)
  return {'dataset_digest':dataset,'scope_digest':scope,'unit_digests':sorted(seen),'native_action_ids':actions,'_unit_documents':units}
 else:raise ValueError('SCIENTIFIC_UNKNOWN_DESIGN_RECORD')
 return {'dataset_digest':dataset,**deepcopy(content)}


def no_release_report(conn,row,payload,authority):
 from . import model_lab_campaign_evidence as evidence
 require(type(payload)is dict and set(payload)=={'final_evaluation','report_sha256'},'SCIENTIFIC_NO_RELEASE_SCHEMA')
 record=evidence._ref(conn,row,payload['final_evaluation'],kinds={'final_evaluation'});result=record['content']
 require(result['outcome']in{'no_gain','inconclusive'}and result['all_release_gates_passed']is False,
  'SCIENTIFIC_NO_RELEASE_RESULT')
 report=evidence._proof(authority,payload['report_sha256'])
 require(type(report)is dict and set(report)=={'final_evaluation_digest','candidate_digest','summary','publication'}
  and report['final_evaluation_digest']==result['evaluation_digest']and report['candidate_digest']==result['candidate_digest']
  and report['publication']=='no_release'and type(report['summary'])is str and 20<=len(report['summary'])<=4000,
  'SCIENTIFIC_NO_RELEASE_REPORT_BINDING')
 return {'dataset_digest':result['dataset_digest'],'matrix_digest':result['matrix_digest'],
  'final_evaluation_digest':result['evaluation_digest'],'candidate_digest':result['candidate_digest'],
  'report_sha256':payload['report_sha256'],'outcome':result['outcome'],'published':False,'release_qualified':False}


def release_publication(conn,row,payload,authority):
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 require(type(payload)is dict and set(payload)=={'final_evaluation','rights_reference','review_ids','delivery_reference'},'SCIENTIFIC_RELEASE_SCHEMA')
 record=evidence._ref(conn,row,payload['final_evaluation'],kinds={'final_evaluation'});result=record['content']
 require(result['outcome']=='improved'and result['all_release_gates_passed']is True
  and result['paired_media_count']>=200 and result['critical_safety']['cases']>=300
  and(result['economics']['within_ten_percent']is True or result.get('accepted_cost_exception')is not None),'SCIENTIFIC_RELEASE_FINAL_GATES')
 if result.get('accepted_cost_exception')is not None:
  exception=evidence._ref(conn,row,result['accepted_cost_exception'],kinds={'release_exception'})['content']
  binding,claims=release_approval_binding(conn,row,{'approval_record_sha256':exception['approval_record_sha256'],
   'candidate_digest':result['candidate_digest'],'evidence_digest':result['base_evaluation_digest'],
   'scope':'operating_cost_regression_exception'},authority)
  require(exception['base_evaluation_digest']==result['base_evaluation_digest']
   and result['economics']['candidate_to_baseline_ratio']<=claims['limit'],'SCIENTIFIC_RELEASE_COST_EXCEPTION_CHANGED')
  power._assessments(conn,row,exception['assessment_ids'],kind='campaign_budget',binding=binding)
 rights=evidence._ref(conn,row,payload['rights_reference'],kinds={'release_rights'})['content']
 binding,_=release_approval_binding(conn,row,{'approval_record_sha256':rights['approval_record_sha256'],
  'candidate_digest':result['candidate_digest'],'evidence_digest':result['evaluation_digest'],'scope':'noncommercial_adapter_redistribution'},authority)
 power._assessments(conn,row,rights['assessment_ids'],kind='rights',binding=binding)
 require(rights.get('distribution_approved')is True and rights.get('candidate_digest')==result['candidate_digest']
  and power._utc(rights['expires_at'])>now(),'SCIENTIFIC_RELEASE_REDISTRIBUTION_RIGHTS')
 reviewers=power._assessments(conn,row,payload['review_ids'],kind='release',binding=result['evaluation_digest'])
 require(all(value['reviewer_id']in result['independent_reviewer_ids']for value in reviewers),'SCIENTIFIC_RELEASE_BLINDED_REVIEWERS')
 delivery=evidence._ref(conn,row,payload['delivery_reference'],kinds={'release_delivery'})['content']
 require(delivery.get('source_kind')=='authenticated_artifact_delivery'
  and delivery.get('published')is True and delivery.get('all_remote_bytes_verified')is True
  and delivery.get('candidate_digest')==result['candidate_digest']and delivery.get('final_evaluation_digest')==result['evaluation_digest']
  and set(delivery.get('artifact_roles',[]))>={'adapter','configuration','model_card','evaluation','license'}
  and delivery.get('base_revision')==core.definitions.POLICY['base_revision'], 'SCIENTIFIC_RELEASE_ACTUAL_DELIVERY_REQUIRED')
 return {'dataset_digest':result['dataset_digest'],'matrix_digest':result['matrix_digest'],
  'candidate_digest':result['candidate_digest'],'final_evaluation_digest':result['evaluation_digest'],
  'delivery_reference':payload['delivery_reference'],'reviewer_count':len(payload['review_ids']),
  'distribution_approved':True,'release_qualified':True,
  '_independent_review':{'dataset_digest':result['dataset_digest'],'candidate_digest':result['candidate_digest'],
   'independent':True,'decision':'approve','blinded':True,'reviewer_count':len(payload['review_ids']),
   'assessment_ids':payload['review_ids'],'final_evaluation_digest':result['evaluation_digest']}}


def validate(conn,row,kind,payload,authority):
 """Exact local registrar dispatch; model/browser flags never select gates."""
 require(type(payload)is dict,'SCIENTIFIC_RESULT_PAYLOAD')
 if kind in{'validation_measurements','human_measurements'}:
  value=human_units(conn,row,payload)if kind=='human_measurements'else measurement_report(conn,row,payload,authority)
  require(value['evaluation_split']=='validation','SCIENTIFIC_NO_TEST_TO_VALIDATION_LEAKAGE')
  return value
 if kind=='final_measurements':
  require(set(payload)=={'producer','payload'}and payload['producer']in{'automatic','human'},'SCIENTIFIC_FINAL_MEASUREMENT_PRODUCER')
  value=human_units(conn,row,payload['payload'])if payload['producer']=='human'else measurement_report(conn,row,payload['payload'],authority)
  require(value['evaluation_split']=='test','SCIENTIFIC_FINAL_TEST_ONLY')
  return value
 if kind in{'statistical_design_review','operational_design_record','critical_safety_evaluation_record','campaign_budget','budget_calibration'}:
  return design_record(conn,row,kind,payload,authority)
 if kind=='technique_result':return comparison_result(conn,row,payload)
 if kind=='final_evaluation':return final_evaluation(conn,row,payload,authority)
 if kind=='operating_cost_measurements':return economics_report(conn,row,payload,authority)
 if kind=='no_release_report':return no_release_report(conn,row,payload,authority)
 if kind=='release_rights':return release_rights(conn,row,payload,authority)
 if kind=='release_exception':return release_exception(conn,row,payload,authority)
 if kind=='release_publication':return release_publication(conn,row,payload,authority)
 if kind=='actual_final_source_audit':
  from .model_lab_campaign_final import resolve_final_evaluation
  require(set(payload)=={'run_id'},'SCIENTIFIC_FINAL_AUDIT_REFERENCE_ONLY')
  return deepcopy(resolve_final_evaluation(conn,row,payload['run_id'])['actual_source_audit']['content'])
 if kind=='independent_review':
  from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
  require(set(payload)=={'final_evaluation','review_ids'},'SCIENTIFIC_INDEPENDENT_RELEASE_REVIEW')
  final=evidence._ref(conn,row,payload['final_evaluation'],kinds={'final_evaluation'})['content']
  reviewers=power._assessments(conn,row,payload['review_ids'],kind='release',binding=final['evaluation_digest'])
  require(all(value['reviewer_id']in final['independent_reviewer_ids']for value in reviewers),'SCIENTIFIC_RELEASE_BLINDED_REVIEWERS')
  return {'dataset_digest':final['dataset_digest'],'candidate_digest':final['candidate_digest'],'independent':True,
   'decision':'approve','blinded':True,'reviewer_count':len(reviewers),'assessment_ids':payload['review_ids']}
 raise ValueError('SCIENTIFIC_RESULT_KIND_UNAVAILABLE')
