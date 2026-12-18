"""Actual deterministic CPU tests; synthetic receipts do not qualify inference."""
from copy import deepcopy
import pytest
from services.api import model_lab as lab
from services.api.test_model_lab import cfg,measurement
from . import verifier_checks as v

def packet():
 config=cfg();candidate='ltx25-candidate-lab_'+'a'*32;records=[]
 for metric in ('heldout_denoising_loss','synchronized_denoising_seconds','peak_vram_bytes'):
  for sample in range(2):
   for variant in ('baseline','candidate'):
    row=measurement(config,variant,metric=metric,sample=sample,value=2+sample,qualified=False);row['version_id']=lab.BASE_VERSION if variant=='baseline'else candidate;records.append(row)
 return {'experiment_id':'lab_'+'a'*32,'config':config,'native':{'training':{'updates':2,'grad_norms':[.1,.2],'losses':[.3,.2],'adapter_delta_l2':.1,'trainable_parameters':4096},'timing':{'wall_seconds':10.,'gpu_allocated_seconds':9.,'peak_vram_bytes':1024,'actual_operating_cost':None,'cost_status':'Unconfigured operating-cost source.'},'quality_qualified':False,'full_state_resume_supported':False},'native_receipt':{'native_confirmed':True,'adapter_sha256':'b'*64,'receipt_sha256':'c'*64},'measurements':records}

@pytest.mark.parametrize('role',sorted(v.ROLES))
def test_each_verifier_executes_distinct_tests_and_receipt_is_bound(role):
 value=v.run(role,packet());assert value['passed'],value
 assert value['digest']==v.spec.digest({key:x for key,x in value.items()if key!='digest'})
 assert len(value['checks'])>=10

def test_roles_do_not_share_the_same_fixed_test_suite():
 suites=[set(v.run(role,packet())['checks'])for role in v.ROLES]
 assert all(a!=b for index,a in enumerate(suites)for b in suites[index+1:])

@pytest.mark.parametrize('mutation',[lambda p:p['config']['dataset'].update(digest='f'*64),lambda p:p['config']['dataset']['rights'].update(external_assets=True),lambda p:p['config']['base'].update(upstream_revision='foreign'),lambda p:p['config']['policy'].update(production_eligible=True)])
def test_data_verifier_blocks_unpinned_provenance_or_release(mutation):
 p=packet();mutation(p);assert not v.run('data_verifier',p)['passed']

@pytest.mark.parametrize('field,value',[('updates',1),('updates',True),('grad_norms',[0.,.2]),('grad_norms',[float('nan'),.2]),('losses',[float('inf'),.1]),('adapter_delta_l2',0.),('trainable_parameters',0)])
def test_training_verifier_detects_missing_actual_optimizer_evidence(field,value):
 p=packet();p['native']['training'][field]=value;assert not v.run('training_verifier',p)['passed']

@pytest.mark.parametrize('field,value',[('native_confirmed',False),('adapter_sha256','foreign'),('receipt_sha256','')])
def test_training_verifier_requires_confirmed_adapter_and_drain_receipt(field,value):
 p=packet();p['native_receipt'][field]=value;assert not v.run('training_verifier',p)['passed']

@pytest.mark.parametrize('mutation',[lambda p:p['measurements'][0].update(seed=999),lambda p:p['measurements'][0].update(cohort_digest='f'*64),lambda p:p['measurements'][0].update(version_id='foreign'),lambda p:p['measurements'].pop(0),lambda p:p['measurements'].append(deepcopy(p['measurements'][0])),lambda p:p['native'].update(quality_qualified=True)])
def test_evaluation_verifier_rejects_unpaired_missing_duplicate_or_promoted_claims(mutation):
 p=packet();mutation(p);assert not v.run('evaluation_verifier',p)['passed']

def test_unknown_role_cannot_be_claimed_as_a_verifier():
 with pytest.raises(ValueError):v.run('master',packet())

def reference_packet():
 p=packet();p['config']=cfg(mode='reference_lora')
 rows=[{'sample_id':sample['source_sample_id'],'variant':variant,'seed':sample['seed'],'reference_prefix_exact':True,'reference_latent_planes':1,'reference_prefix_tokens':100,'reference_prefix_elements':12800}for sample in p['config']['evaluation']['samples']for variant in ('baseline','candidate')]
 p['native']['reference_conditioning']={'enabled':True,'checked_samples':4,'exact_samples':4,'all_samples_exact':True,'checks':rows}
 for item in p['measurements']:
  item['cohort_digest']=p['config']['evaluation']['cohort_digest'];item['settings_digest']=p['config']['evaluation']['settings_digest']
  if item['metric_id']in {'synchronized_denoising_seconds','peak_vram_bytes'}:item['raw'].update(reference_prefix_exact=True,reference_latent_planes=1,warmup_iterations=1,generation_steps=8,reset_peak=True)
 return p

def test_reference_contract_requires_actual_complete_latent_and_warmup_evidence():
 for role in ('training_verifier','evaluation_verifier'):assert v.run(role,reference_packet())['passed']

@pytest.mark.parametrize('mutation',[lambda p:p['native']['reference_conditioning']['checks'].pop(),lambda p:p['native']['reference_conditioning']['checks'][0].update(reference_prefix_exact=False),lambda p:p['native']['reference_conditioning'].update(all_samples_exact=False),lambda p:p['native']['reference_conditioning']['checks'][0].update(seed=999)])
def test_reference_prefix_missing_changed_or_unpaired_blocks_training_verifier(mutation):
 p=reference_packet();mutation(p);assert not v.run('training_verifier',p)['passed']

def test_missing_reference_or_warmup_raw_evidence_blocks_evaluation_verifier():
 p=reference_packet();next(row for row in p['measurements']if row['metric_id']=='peak_vram_bytes')['raw']['warmup_iterations']=0
 assert not v.run('evaluation_verifier',p)['passed']
