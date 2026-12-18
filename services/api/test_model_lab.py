"""CPU-only configuration, immutable pairing and statistical honesty checks."""
from copy import deepcopy
import math
import pytest
from fastapi import HTTPException
from . import model_lab as lab, model_lab_metrics as m

def ready():
 return {'enabled':True,'modes':{'lora':True,'reference_lora':True},'pins':{key:('sha256:'if key=='runtime_image_digest'else'')+'a'*64 for key in lab.PIN_KEYS}|{'dataset_digest':lab.dataset_manifest()['digest']}}

def cfg(**params):return lab.configuration({'request_id':'test-request',**params},ready())

def measurement(config,variant='baseline',*,metric='latency_seconds',sample=0,value=2,qualified=True):
 source=config['evaluation']['samples'][sample]
 return {'sample_id':source['id'],'variant':variant,'metric_id':metric,'value':value,'status':'measured','reason':'','cohort_digest':config['evaluation']['cohort_digest'],'prompt_digest':source['prompt_digest'],'seed':source['seed'],'settings_digest':config['evaluation']['settings_digest'],'version_id':lab.BASE_VERSION if variant=='baseline'else'candidate-test','method_id':'native-monotonic-v1','qualified':qualified,'raw':{'elapsed_seconds':value}}

def test_pins_match_actual_six_component_base_and_heldout_dataset():
 config=cfg()
 assert config['base']['upstream_revision']=='49b093a39c19169a8a81721dcc541e07e945232f'
 assert config['base']['native_source_revision']=='f0f2f8607189c78a72420b2b63cb1975b5eca179'
 assert len(config['base']['files'])==6
 assert len(config['evaluation']['samples'])==2
 assert config['evaluation']['samples'][0]['prompt_digest']==lab.dataset_manifest()['scenes'][4]['prompt_digest']
 assert config['policy']['purpose']=='noncommercial_research'
 assert config['policy']['production_eligible']is False

@pytest.mark.parametrize('field,value',[('mode','full'),('rank',8),('steps',5),('steps',True),('seed',43),('width',720),('height',1080),('num_frames',720),('frame_rate',25),('batch_size',2),('gradient_accumulation_steps',2),('learning_rate',0.5),('evaluation_seeds',[True,43]),('sample_count',3),('max_execution_seconds',3600),('max_storage_bytes',2**40),('max_credits',501),('max_credits',True),('dataset_id','/tmp/custom-data'),('workspace_id','foreign')])
def test_unreviewed_or_caller_authority_configuration_rejected(field,value):
 with pytest.raises(HTTPException):cfg(**{field:value})

def test_four_samples_distinct_and_lower_learning_rate_supported():
 config=cfg(sample_count=4,learning_rate=0.00005,rank=4,steps=4)
 assert len({s['id']for s in config['evaluation']['samples']})==4
 assert len({s['prompt_digest']for s in config['evaluation']['samples']})==2
 assert len({s['seed']for s in config['evaluation']['samples']})==2

def test_evaluation_freezes_conditioning_sampler_objective_and_warmup():
 settings=cfg()['evaluation']['settings']
 assert settings['conditioning_mode']=='lora'
 assert settings['sampler']=='8-step-unguided-video-only-Euler'and settings['generation_steps']==8
 assert settings['objective']=='video-velocity-mse'and settings['objective_sigma']==0.5
 assert settings['warmup_iterations']==1

def test_reference_and_unconditioned_cohort_and_settings_digests_differ():
 plain=cfg(mode='lora')['evaluation'];reference=cfg(mode='reference_lora')['evaluation']
 assert plain['samples']==reference['samples']
 assert plain['settings']['conditioning_mode']=='lora'and reference['settings']['conditioning_mode']=='reference_lora'
 assert plain['settings_digest']!=reference['settings_digest']and plain['cohort_digest']!=reference['cohort_digest']

@pytest.mark.parametrize('variant',['baseline','candidate'])
def test_metrics_from_another_conditioning_mode_are_rejected(variant):
 plain=cfg(mode='lora');reference=cfg(mode='reference_lora');record=measurement(plain,variant)
 with pytest.raises(ValueError,match='UNPAIRED_MEASUREMENT'):m.validate(record,reference,'candidate-test')
 # Relabeling a cohort cannot conceal the incompatible conditioning settings.
 record['cohort_digest']=reference['evaluation']['cohort_digest']
 with pytest.raises(ValueError,match='UNPAIRED_MEASUREMENT'):m.validate(record,reference,'candidate-test')

@pytest.mark.parametrize('field',['cohort_digest','prompt_digest','seed','settings_digest','version_id','sample_id'])
def test_unrelated_model_prompt_seed_and_setting_cannot_be_aggregated(field):
 config=cfg();row=measurement(config);row[field]=99 if field=='seed'else'wrong'
 with pytest.raises(ValueError):m.aggregate(config,[row],'candidate-test')

@pytest.mark.parametrize('value',[float('nan'),float('inf'),-1,True,'1',None])
def test_invalid_measurements_never_become_scores(value):
 config=cfg();row=measurement(config,value=value)
 with pytest.raises(ValueError):m.validate(row,config,'candidate-test')

def test_no_measurement_has_null_metrics_and_never_zero_or_qualified():
 values=m.aggregate(cfg(),[],'candidate-test')
 assert all(x['value']is None and x['n']==0 and not x['qualified']and not x['paired']and x['ci95']is None for x in values)

def test_baseline_alone_cannot_be_compared_to_candidate():
 config=cfg();summary=m.aggregate(config,[measurement(config)],'candidate-test')
 item=next(x for x in summary if x['id']=='latency_seconds')
 assert item['n']==0 and item['delta']is None and not item['paired']

def test_paired_delta_ci_and_partial_coverage_are_explicit():
 config=cfg();records=[]
 for i,(a,b)in enumerate([(4,2),(8,5)]):records.extend([measurement(config,sample=i,value=a),measurement(config,'candidate',sample=i,value=b)])
 summary=m.aggregate(config,records,'candidate-test');item=next(x for x in summary if x['id']=='latency_seconds')
 assert item['baseline']==6 and item['candidate']==3.5 and item['delta']==-2.5 and item['n']==2 and item['expected_n']==2
 assert item['ci95'][0]<-2.5<item['ci95'][1]and'paired Student-t'in item['ci95_method']
 partial=m.aggregate(config,records[:2],'candidate-test');item=next(x for x in partial if x['id']=='latency_seconds')
 assert item['n']==1 and item['expected_n']==2 and item['ci95']is None

def test_synthetic_pixel_similarity_cannot_claim_identity_qualification():
 config=cfg();row=measurement(config,metric='synthetic_pixel_similarity',value=.9,qualified=True)
 with pytest.raises(ValueError,match='PROXY'):m.validate(row,config,'candidate-test')
 row['qualified']=False
 other={**row,'variant':'candidate','version_id':'candidate-test'}
 item=next(x for x in m.aggregate(config,[row,other],'candidate-test')if x['id']=='synthetic_pixel_similarity')
 assert item['value']==.9 and item['status']=='proxy'and not item['qualified']

def test_unqualified_embedding_method_cannot_claim_perceptual_success():
 config=cfg();row=measurement(config,metric='identity_similarity',value=.9)
 with pytest.raises(ValueError,match='METHOD_NOT_QUALIFIED'):m.validate(row,config,'candidate-test')
 row['qualified']=False;assert m.validate(row,config,'candidate-test')['qualified']is False

def test_unavailable_metric_requires_reason_and_null_value():
 config=cfg();row=measurement(config);row.update(status='unavailable',value=None,qualified=False,reason='No native measurement exists.')
 assert m.validate(row,config,'candidate-test')['value']is None
 row['value']=0
 with pytest.raises(ValueError):m.validate(row,config,'candidate-test')

def test_mixed_evaluators_and_conflicting_duplicate_samples_fail_closed():
 config=cfg();a=measurement(config);b=measurement(config,'candidate');b['method_id']='unrelated-evaluator'
 with pytest.raises(ValueError,match='UNPAIRED_METHOD'):m.aggregate(config,[a,b],'candidate-test')
 with pytest.raises(ValueError,match='DUPLICATE'):m.aggregate(config,[a,{**a,'value':3}],'candidate-test')

def test_release_gate_never_promotes_noncommercial_pilot_even_with_approvals():
 row={'id':'exp','status':'completed','operator_id':'operator'}
 tasks=[{'status':'completed'}for _ in lab.ROLES]
 reviews=[{'kind':kind,'reviewer_id':'independent','decision':'approve'}for kind in ('quality','identity','motion','lip_sync','accessibility')]
 result=lab.release_gate(row,tasks,[],reviews,{'id':'candidate'})
 assert not result['qualified']and not result['production_eligible']and'commercial_release_authorization'in result['missing']

def test_runtime_requires_complete_pinned_attestations():
 for key in lab.PIN_KEYS:
  value=ready();value['pins'].pop(key)
  with pytest.raises(HTTPException):lab.runtime_pins(value)

def test_bounded_delegation_survives_natural_stepup_expiry_but_not_revocation():
 from datetime import timedelta
 admitted=lab.now();original=admitted+timedelta(minutes=5);deadline=admitted+timedelta(hours=1)
 value={'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':original.isoformat(),'execution_expires_at':deadline.isoformat()}
 assert lab.delegation_valid(value,original,at=admitted+timedelta(minutes=20))
 assert not lab.delegation_valid(value,original-timedelta(seconds=1),at=admitted+timedelta(minutes=20))
 assert not lab.delegation_valid(value,original,at=deadline)
 assert not lab.delegation_valid({**value,'execution_expires_at':(deadline+timedelta(seconds=1)).isoformat()},original,at=admitted)

@pytest.mark.parametrize('payload',[{},None,{'internal_purpose':'model_lab'},{'internal_purpose':'model_lab','model_lab_context':{'role':'master'}},{'internal_purpose':'model_lab','model_lab_context':{'experiment_id':'../foreign','slot':'master','role':'master','round':0,'config_sha256':'a'*64}}])
def test_malformed_child_context_cannot_query_database(payload):
 class NoDatabase:
  def execute(self,*_):raise AssertionError('Malformed child must be rejected before SQL.')
 assert lab.child_live(NoDatabase(),'job-test',payload)is False
