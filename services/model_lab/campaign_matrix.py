"""Closed matrix validation and validation-only repeat selection definitions."""
from copy import deepcopy
import re
from ml.ltx_lab import campaign,spec

REPEAT_SCHEMA='ltx-campaign-validation-repeat-policy-v1'
SELECTION_RULE='highest-independent-scene-mean-primary-gain; lexicographic-trial-tie'


def require(value,code):
    if not value:raise ValueError(code)


def repeat_policy(seed,alternatives):
    require(type(seed)is int and seed in{43,44},'MATRIX_REPEAT_SEED')
    value={'schema_version':REPEAT_SCHEMA,'training_seed':seed,'selection_rule':SELECTION_RULE,
           'selection_split':'validation','endpoint':'primary','alternatives':deepcopy(alternatives)}
    return {**value,'policy_digest':spec.digest(value)}


def deferred(value):return type(value)is dict and value.get('schema_version')==REPEAT_SCHEMA


def effective_recipe(item):
    config=item.get('native_config')
    if deferred(config):return None
    return config['recipe_digest']if config is not None else None


def validate_comparisons(payload,records,*,dataset_digest,settings,validation_ids):
    definition=campaign.matrix();trials={row['id']:row for row in definition['trials']}
    controls={row['id']:row for row in definition['baseline_controls']}
    comparisons=payload['comparisons'];envelope=payload['execution_envelope']
    require(type(comparisons)is list and len(comparisons)==30
        and {row.get('id')for row in comparisons}==set(trials)|set(controls)|{'R01','R02'},'MATRIX_ALL_COMPARISONS')
    require(records and all(row['split']in{'train','validation'}for row in records),'MATRIX_TRAIN_VALIDATION_ONLY')
    settings_digest=settings['settings_digest'];allowed_seeds=settings['generation_seeds']
    eligible=set(validation_ids);reference_schedule=None;native_calls=0;recipes=set()
    for item in comparisons:
        require(type(item)is dict and set(item)=={'id','techniques','recipe_digest','native_config','inference_schedule','selected_from_validation'},'MATRIX_COMPARISON_FIELDS')
        ident=item['id'];config=item['native_config']
        if ident in controls:
            require(config is None and item['techniques']==['T0']and item['recipe_digest']==spec.digest(controls[ident])
                and item['selected_from_validation']is None,'MATRIX_BASELINE_CONTROL')
        elif ident in trials:
            campaign.validate_run(config,records)
            require(config['trial_id']==ident and config['recipe_digest']==trials[ident]['recipe_digest']==item['recipe_digest']
                and config['recipe']['training_seed']==42 and item['techniques']==trials[ident]['techniques']
                and item['selected_from_validation']is None,'MATRIX_SCREENING_RECIPE')
            _envelope(config,envelope,dataset_digest);recipes.add(config['recipe_digest']);native_calls+=1
        else:
            seed=43 if ident=='R01'else 44
            require(deferred(config)and set(config)=={'schema_version','training_seed','selection_rule','selection_split','endpoint','alternatives','policy_digest'}
                and config['training_seed']==seed and config['selection_rule']==SELECTION_RULE and config['selection_split']=='validation'
                and config['endpoint']=='primary'and item['techniques']==['T9']and item['selected_from_validation']=='deferred'
                and config['policy_digest']==spec.digest({k:v for k,v in config.items()if k!='policy_digest'})
                and item['recipe_digest']==config['policy_digest']and set(config['alternatives'])==set(trials),'MATRIX_REPEAT_POLICY')
            for trial,native in config['alternatives'].items():
                campaign.validate_run(native,records);_envelope(native,envelope,dataset_digest)
                expected=deepcopy(trials[trial]['recipe']);expected['training_seed']=seed
                require(native['trial_id']==trial and native['recipe']==expected,'MATRIX_REPEAT_ALTERNATIVE')
                recipes.add(native['recipe_digest'])
            native_calls+=1
        schedule=item['inference_schedule'];require(type(schedule)is list and 1<=len(schedule)<=10000,'MATRIX_INFERENCE_COUNT')
        found=set();groups={}
        for case in schedule:
            require(type(case)is dict and set(case)=={'sample_id','seed','variant','settings_digest'}
                and case['sample_id']in eligible and type(case['seed'])is int and case['seed']in allowed_seeds
                and case['settings_digest']==settings_digest and case['variant']in{'baseline','candidate'},'MATRIX_FROZEN_INFERENCE')
            key=(case['sample_id'],case['seed'],case['variant']);require(key not in found,'MATRIX_DUPLICATE_INFERENCE');found.add(key)
            groups.setdefault(key[:2],set()).add(case['variant'])
        variants={'baseline'}if ident in controls else{'baseline','candidate'}
        require(all(value==variants for value in groups.values()),'MATRIX_MATCHED_BASELINE_CANDIDATE')
        keys=set(groups)
        if reference_schedule is None:reference_schedule=keys
        else:require(keys==reference_schedule,'MATRIX_COMMON_VALIDATION_COHORT')
        require(keys=={(sample,seed)for sample in eligible for seed in allowed_seeds},
                'MATRIX_COMPLETE_SAMPLE_SEED_COVERAGE')
        native_calls+=len(schedule)
    return {'planned_native_operations':native_calls,'recipe_candidates':sorted(recipes),
            'validation_schedule_digest':spec.digest(sorted(reference_schedule))}


def pipeline_cap(envelope):
    """Explicit whole-host cap; legacy documents never gain extra time."""
    require(type(envelope)is dict and type(envelope.get('max_wall_seconds'))is int
        and 60<=envelope['max_wall_seconds']<=7200,'MATRIX_EXECUTOR_WALL_ENVELOPE')
    value=envelope.get('max_pipeline_wall_seconds',envelope['max_wall_seconds'])
    require(type(value)is int and envelope['max_wall_seconds']<=value<=18000,'MATRIX_PIPELINE_WALL_ENVELOPE')
    return value


def _envelope(config,envelope,dataset):
    pipeline_cap(envelope)
    require(config['dataset_digest']==dataset and config['physical_device']in envelope['physical_devices']
        and config['steps']==envelope['max_steps']and config['max_wall_seconds']==envelope['max_wall_seconds']
        and config['max_output_bytes']==envelope['max_storage_bytes'],'MATRIX_FULL_RECIPE_ENVELOPE')
