"""Distinct executed CPU checks for the three verifier application agents.

These are deterministic checks of the original dataset and actual native
receipts. They neither ask an LLM to claim tests ran nor infer visual quality
from denoising loss. No GPU, network, database or caller-supplied path is used.
"""
from __future__ import annotations

import hashlib
import math
import re
from ml.ltx_lab import dataset, spec
from services.api import model_lab_metrics as metrics

ROLES={'data_verifier','training_verifier','evaluation_verifier'}
SHA=re.compile(r'^[0-9a-f]{64}$')

def _finite(value,*,positive=False):
 return type(value)in {int,float}and math.isfinite(value)and(value>0 if positive else value>=0)

def _data(packet):
 config=packet.get('config',{});manifest=dataset.dataset_manifest();scenes=manifest['scenes']
 train=[row for row in scenes if row['split']=='train'];held=[row for row in scenes if row['split']=='evaluation']
 source=config.get('base',{});rights=config.get('dataset',{}).get('rights',{})
 checks={
  'original_dataset_digest_matches':config.get('dataset',{}).get('digest')==manifest['digest']and manifest['digest']==spec.digest({key:value for key,value in manifest.items()if key!='digest'}),
  'original_synthetic_cc0_provenance':rights==manifest['rights']and rights.get('license')=='CC0-1.0'and rights.get('origin')=='original-procedural-geometry'and rights.get('external_assets')is False and rights.get('contains_people')is False and rights.get('user_purpose_attested')is True,
  'frozen_base_six_components':all(source.get(key)==value for key,value in spec.base.snapshot_manifest().items())and len(source.get('files',[]))==6 and source.get('native_source_revision')==spec.base.NATIVE_SOURCE_REVISION,
  'exact_original_training_and_holdout_counts':len(train)==4 and len(held)==2,
  'disjoint_train_holdout_scene_seeds':not {row['scene_seed']for row in train}&{row['scene_seed']for row in held},
  'disjoint_train_holdout_character_identities':not {row['character_id']for row in train}&{row['character_id']for row in held},
  'unique_scene_ids_and_seeds':len({row['sample_id']for row in scenes})==len(scenes)==len({row['scene_seed']for row in scenes}),
  'every_caption_digest_matches':all(row['prompt_digest']==spec.digest(row['prompt'])for row in scenes),
  'noncommercial_pilot_scope':config.get('policy',{}).get('purpose')=='noncommercial_research'and config.get('policy',{}).get('production_eligible')is False and config.get('policy',{}).get('devices')==[0,4],
 }
 # Only the repository-owned original fixture reaches the CPU renderer.
 first,coordinates=dataset.render_frames(held[0]);second,repeat=dataset.render_frames(held[0])
 first_hashes=[hashlib.sha256(image.tobytes()).hexdigest()for image in first]
 second_hashes=[hashlib.sha256(image.tobytes()).hexdigest()for image in second]
 checks['original_render_deterministic']=first_hashes==second_hashes and coordinates==repeat
 checks['original_render_bucket_and_sequence']=len(first)==len(second)==spec.FRAMES and all(image.mode=='RGB'and image.size==(spec.WIDTH,spec.HEIGHT)for image in first+second)and [row['frame']for row in coordinates]==list(range(spec.FRAMES))
 return checks

def _training(packet):
 config=packet.get('config',{});native=packet.get('native',{});training=native.get('training',{});timing=native.get('timing',{});receipt=packet.get('native_receipt',{})
 steps=config.get('parameters',{}).get('steps');gradients=training.get('grad_norms');losses=training.get('losses')
 checks={
  'exact_bounded_optimizer_updates':type(steps)is int and 1<=steps<=4 and type(training.get('updates'))is int and training['updates']==steps,
  'nonzero_finite_gradient_every_update':type(gradients)is list and len(gradients)==steps and all(_finite(value,positive=True)for value in gradients),
  'finite_training_loss_every_update':type(losses)is list and len(losses)==steps and all(_finite(value)for value in losses),
  'adapter_parameters_actually_changed':_finite(training.get('adapter_delta_l2'),positive=True),
  'bounded_nonzero_trainable_parameters':type(training.get('trainable_parameters'))is int and 0<training['trainable_parameters']<100_000_000,
  'confirmed_native_adapter_identity':receipt.get('native_confirmed')is True and isinstance(receipt.get('adapter_sha256'),str)and SHA.fullmatch(receipt['adapter_sha256'])is not None,
  'verified_drained_terminal_receipt':isinstance(receipt.get('receipt_sha256'),str)and SHA.fullmatch(receipt['receipt_sha256'])is not None,
  'measured_run_wall_and_memory':_finite(timing.get('wall_seconds'),positive=True)and _finite(timing.get('gpu_allocated_seconds'),positive=True)and type(timing.get('peak_vram_bytes'))is int and timing['peak_vram_bytes']>0,
  'perceptual_quality_not_promoted':native.get('quality_qualified')is False,
  'full_state_resume_not_fabricated':native.get('full_state_resume_supported')is False,
  'operating_cost_not_invented':timing.get('actual_operating_cost')is None and isinstance(timing.get('cost_status'),str)and bool(timing['cost_status']),
 }
 if 'adapter_sha256'in native:checks['packet_adapter_matches_confirmed_receipt']=native['adapter_sha256']==receipt.get('adapter_sha256')
 if config.get('parameters',{}).get('mode')=='reference_lora':
  reference=native.get('reference_conditioning',{});rows=reference.get('checks',[])
  expected={(sample['source_sample_id'],variant,sample['seed'])for sample in config['evaluation']['samples']for variant in ('baseline','candidate')}
  valid=type(rows)is list and all(type(item)is dict for item in rows)
  actual={(item.get('sample_id'),item.get('variant'),item.get('seed'))for item in rows}if valid else set()
  checks['actual_reference_prefix_coverage']=valid and len(rows)==len(expected)and actual==expected and reference.get('enabled')is True and reference.get('checked_samples')==len(expected)
  checks['actual_reference_prefix_exact']=valid and bool(rows)and reference.get('all_samples_exact')is True and reference.get('exact_samples')==len(expected)and all(item.get('reference_prefix_exact')is True and item.get('reference_latent_planes')==1 and _finite(item.get('reference_prefix_tokens'),positive=True)and _finite(item.get('reference_prefix_elements'),positive=True)for item in rows)
 return checks

def _evaluation(packet):
 config=packet.get('config',{});records=packet.get('measurements');native=packet.get('native',{})
 checks={'canonical_records_present':type(records)is list and 0<len(records)<=256,'one_candidate_version':False,'strict_per_sample_bindings_valid':False,'no_duplicate_sample_measurements':False,'paired_methods_and_aggregates_valid':False,'complete_paired_heldout_loss':False,'complete_paired_synchronized_timing':False,'complete_paired_peak_memory':False,'identity_and_human_quality_unqualified':False,'same_fixed_evaluation_cohort':False}
 if not checks['canonical_records_present']:return checks
 candidates={row.get('version_id')for row in records if type(row)is dict and row.get('variant')=='candidate'}
 experiment_id=packet.get('experiment_id')
 checks['one_candidate_version']=isinstance(experiment_id,str)and re.fullmatch(r'lab_[0-9a-f]{32}',experiment_id)is not None and candidates=={'ltx25-candidate-'+experiment_id}
 if not checks['one_candidate_version']:return checks
 candidate=next(iter(candidates))
 try:
  checked=[metrics.validate(row,config,candidate)for row in records]
  checks['strict_per_sample_bindings_valid']=True
  keys=[(row['sample_id'],row['variant'],row['metric_id'])for row in checked]
  checks['no_duplicate_sample_measurements']=len(keys)==len(set(keys))
  summaries=metrics.aggregate(config,checked,candidate);checks['paired_methods_and_aggregates_valid']=True
  expected=len(config['evaluation']['samples']);by_id={row['id']:row for row in summaries}
  for key,metric in [('complete_paired_heldout_loss','heldout_denoising_loss'),('complete_paired_synchronized_timing','synchronized_denoising_seconds'),('complete_paired_peak_memory','peak_vram_bytes')]:
   item=by_id[metric];checks[key]=item['paired']is True and item['n']==expected>=2 and item['ci95']is not None
  checks['same_fixed_evaluation_cohort']=all(row['cohort_digest']==config['evaluation']['cohort_digest']and row['settings_digest']==config['evaluation']['settings_digest']for row in checked)
  checks['identity_and_human_quality_unqualified']=native.get('quality_qualified')is False and all(not row['qualified']and row['status']=='unavailable'for row in summaries if row['id']in {'identity_similarity','reference_similarity','human_quality','lip_sync'})
  if config['parameters']['mode']=='reference_lora':
   performance=[item for item in checked if item['metric_id']in {'synchronized_denoising_seconds','peak_vram_bytes'}]
   checks['reference_and_warmup_bound_to_each_measured_pair']=len(performance)==expected*4 and all(item['raw'].get('reference_prefix_exact')is True and item['raw'].get('reference_latent_planes')==1 and item['raw'].get('warmup_iterations')==config['evaluation']['settings']['warmup_iterations']==1 and item['raw'].get('generation_steps')==8 and item['raw'].get('reset_peak')is True for item in performance)
 except (ValueError,TypeError,KeyError):pass
 return checks

def run(role,packet):
 if role not in ROLES:raise ValueError('MODEL_LAB_FIXED_VERIFIER_ROLE')
 if type(packet)is not dict:raise ValueError('MODEL_LAB_FIXED_VERIFIER_PACKET')
 method='ltx-model-lab-'+role.replace('_','-')+'-executed-cpu-v1'
 try:checks={'data_verifier':_data,'training_verifier':_training,'evaluation_verifier':_evaluation}[role](packet)
 except (ValueError,TypeError,KeyError,OSError,OverflowError):checks={'bounded_verifier_input_valid':False}
 checks={name:bool(value)for name,value in checks.items()}
 receipt={'method':method,'checks':checks,'passed':bool(checks)and all(checks.values())}
 return {**receipt,'digest':spec.digest(receipt)}
