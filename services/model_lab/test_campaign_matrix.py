"""Complete synthetic matrix definitions; no training/evaluation evidence."""
from copy import deepcopy
import pytest
from ml.ltx_lab import campaign,spec
from ml.ltx_lab.test_campaign import record
from . import campaign_matrix as matrix

@pytest.fixture
def schedule():
 records=[record(),record(1,split='validation')];dataset='d'*64;definition=campaign.matrix()
 settings={'settings_digest':'a'*64,'generation_seeds':[42,43]};sample='scn09600-cam00'
 def inference(variants):return [{'sample_id':sample,'seed':seed,'variant':variant,'settings_digest':'a'*64}for seed in(42,43)for variant in variants]
 def freeze(trial,seed=42):return campaign.freeze_run(trial,records,dataset,steps=4,validation_ids=[records[1]['sample_id']],max_wall_seconds=300,max_output_bytes=1024**3,physical_device=0,training_seed=seed)
 rows=[{'id':control['id'],'techniques':['T0'],'recipe_digest':spec.digest(control),'native_config':None,'inference_schedule':inference(['baseline']),'selected_from_validation':None}for control in definition['baseline_controls']]
 rows +=[{'id':trial['id'],'techniques':trial['techniques'],'recipe_digest':trial['recipe_digest'],'native_config':freeze(trial['id']),'inference_schedule':inference(['baseline','candidate']),'selected_from_validation':None}for trial in definition['trials']]
 for ident,seed in [('R01',43),('R02',44)]:
  policy=matrix.repeat_policy(seed,{trial['id']:freeze(trial['id'],seed)for trial in definition['trials']})
  rows.append({'id':ident,'techniques':['T9'],'recipe_digest':policy['policy_digest'],'native_config':policy,'inference_schedule':inference(['baseline','candidate']),'selected_from_validation':'deferred'})
 payload={'comparisons':rows,'execution_envelope':{'physical_devices':[0],'max_steps':4,'max_wall_seconds':300,'max_storage_bytes':1024**3}}
 return payload,records,settings,[sample]

def validate(data):
 p,records,settings,ids=data
 return matrix.validate_comparisons(p,records,dataset_digest='d'*64,settings=settings,validation_ids=ids)

def test_full_matrix_defers_selection_and_counts_all_138_native_calls(schedule):
 result=validate(schedule);assert result['planned_native_operations']==138 and len(result['recipe_candidates'])==72

@pytest.mark.parametrize('damage',['none_training','wrong_sample','duplicate_case','missing_candidate','wrong_settings','repeat_best_seed','wrong_repeat_recipe','no_full_envelope','delete_control'])
def test_matrix_fails_closed_for_unexecuted_or_unfrozen_variants(schedule,damage):
 value=deepcopy(schedule);rows=value[0]['comparisons'];trial=rows[4]
 if damage=='none_training':trial['native_config']=None
 elif damage=='wrong_sample':trial['inference_schedule'][0]['sample_id']='scn09999-cam00'
 elif damage=='duplicate_case':trial['inference_schedule'].append(deepcopy(trial['inference_schedule'][0]))
 elif damage=='missing_candidate':trial['inference_schedule']=[row for row in trial['inference_schedule']if row['variant']=='baseline']
 elif damage=='wrong_settings':trial['inference_schedule'][0]['settings_digest']='b'*64
 elif damage=='repeat_best_seed':rows[-1]['native_config']['training_seed']=42
 elif damage=='wrong_repeat_recipe':rows[-1]['native_config']['alternatives']['S00']['recipe']['rank']=16
 elif damage=='no_full_envelope':trial['native_config']['steps']=2
 elif damage=='delete_control':rows.pop(0)
 with pytest.raises((ValueError,TypeError,KeyError)):validate(value)


def test_diagonal_schedule_does_not_cover_full_sample_seed_cartesian_product(schedule):
 value=deepcopy(schedule);value[3].append('scn09601-cam00')
 for comparison in value[0]['comparisons']:
  for case in comparison['inference_schedule']:
   if case['seed']==43:case['sample_id']='scn09601-cam00'
 # Both marginal sets are present, but half of the matched cells are absent.
 with pytest.raises(ValueError,match='MATRIX_COMPLETE_SAMPLE_SEED_COVERAGE'):validate(value)
