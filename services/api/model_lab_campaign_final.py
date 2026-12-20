"""Original final-heldout selection, admission and post-open source custody.

Selection uses canonical validation results only. The complete publisher test
archive is exposed by the importer, so every inventory group is irrevocably
marked in a committed transaction before the importer can run. No function is
invoked at import time; CPU tests use explicit synthetic metadata transports.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import math
from pathlib import Path
from fastapi import HTTPException

from . import model_lab as lab, model_lab_curriculum as core
from . import model_lab_campaigns as flow, model_lab_campaign_evidence as evidence
from .db import digest,jsonb,uid,now,transaction,audit
from .errors import fail
from services.model_lab import campaign_matrix

SCHEMA='ltx-campaign-final-heldout-v1'
PROTOCOL_SCHEMA='ltx-campaign-final-protocol-v1'
FINAL_SLOT='F01'


def require(value,code):
    if not value:raise ValueError(code)


def _record(conn,row,kind,slot,content,*,operator_id):
    """Append a backend-derived immutable record; HTTP supplies no proof flags."""
    previous=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
        (row['id'],kind,slot)).fetchone()
    checksum=digest(content)
    if previous:
        require(previous['head_epoch']==row['head_epoch']and previous['content_sha256']==checksum
                and digest(previous['content'])==checksum,'FINAL_ORIGINAL_RECORD_CHANGED')
        return previous
    _,authority_sha=evidence._authority()
    ident=uid('scientific')
    conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,row['id'],row['workspace_id'],row['head_epoch'],kind,slot,authority_sha,checksum,jsonb(content),checksum,operator_id))
    return {'id':ident,'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':row['head_epoch'],
            'kind':kind,'slot':slot,'content':content,'content_sha256':checksum}


def _bound_record(conn,row,kind,slot):
    record=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
        (row['id'],kind,slot)).fetchone()
    require(record and record['workspace_id']==row['workspace_id']and record['head_epoch']==row['head_epoch']
            and digest(record['content'])==record['content_sha256'],'FINAL_CANONICAL_RECORD_REQUIRED')
    return record


def _protocol(row,matrix,cohort,inventory):
    value=matrix['final_protocol']
    fields={'schema_version','inventory','cohort_digest','schedule','safety_case_ids','safety_inventory_sha256',
            'minimum_independent_reviewers','budget','selection_rule'}
    require(type(value)is dict and set(value)==fields and value['schema_version']==PROTOCOL_SCHEMA
            and value['selection_rule']==campaign_matrix.SELECTION_RULE
            and value['cohort_digest']==cohort['cohort_digest']
            and type(value['minimum_independent_reviewers'])is int
            and value['minimum_independent_reviewers']>=3,'FINAL_FROZEN_PROTOCOL')
    groups={g['source_group_id']for g in cohort['group_records']}
    require(groups and groups<=set(inventory['group_ids']),'FINAL_COHORT_INVENTORY')
    schedule=value['schedule'];require(type(schedule)is list and 200<=len(schedule)<=10000,'FINAL_200_MATCHED_PAIRS')
    identities=set();sample_ids=set();seeds=set()
    for case in schedule:
        require(type(case)is dict and set(case)=={'sample_id','seed','settings_digest'}
                and type(case['sample_id'])is str
                and __import__('re').fullmatch(r'scn[0-9]{5}-cam(?:0[0-9]|1[0-5])',case['sample_id'])
                and case['sample_id'].split('-')[0]in groups and type(case['seed'])is int
                and 0<=case['seed']<=2147483647
                and case['settings_digest']==matrix['inference_settings_digest'],'FINAL_FROZEN_SAMPLE')
        identity=(case['sample_id'],case['seed']);require(identity not in identities,'FINAL_DUPLICATE_PAIR')
        identities.add(identity);sample_ids.add(case['sample_id']);seeds.add(case['seed'])
    require(identities=={(sample,seed)for sample in sample_ids for seed in seeds}
            and seeds==set(matrix['generation_seeds'])
            and {sample.split('-')[0]for sample in sample_ids}==groups,'FINAL_COMPLETE_COHORT_SCHEDULE')
    safety=value['safety_case_ids']
    require(type(safety)is list and 300<=len(safety)<=10000 and len(set(safety))==len(safety)
            and all(type(ident)is str and core.ID.fullmatch(ident)for ident in safety)
            and type(value['safety_inventory_sha256'])is str
            and evidence.curriculum.SHA.fullmatch(value['safety_inventory_sha256']),'FINAL_300_SAFETY_INVENTORY')
    budget=flow._budget(value['budget'])
    from services.workers.media.native.story_video_spec import PRICE_CREDITS
    from ml.ltx_lab.kubric_official import CAPS
    require(budget['max_native_operations']>=2*len(schedule)+len(safety)
            and budget['max_credits']>=16*20+(len(schedule)+len(safety))*9*20+(2*len(schedule)+len(safety))*PRICE_CREDITS,
            'FINAL_COMPLETE_WORK_BUDGET')
    require(budget['max_storage_bytes']>=CAPS['retained_bytes']+len(schedule)*(
        4*matrix['pair_budget']['max_storage_bytes']+2*1024**2)+len(safety)*(4*matrix['pair_budget']['max_storage_bytes']+2*1024**2)+517*1024**2+len(sample_ids)*33*1024**2,
        'FINAL_COMPLETE_STORAGE_BUDGET')
    return deepcopy(value)


def validate_protocol(value,*,cohort,inventory,settings_digest,generation_seeds,pair_budget):
    """Metadata-only validator shared by matrix freeze and final admission."""
    return _protocol(None,{'final_protocol':value,'inference_settings_digest':settings_digest,
        'generation_seeds':generation_seeds,'pair_budget':pair_budget},cohort,inventory)


def _canonical_results(conn,row,matrix):
    from .model_lab_campaign_results import verify_comparison_record
    expected={item['id']for item in matrix['comparisons']}
    require(len(expected)==30,'FINAL_COMPLETE_T0_T9_MATRIX')
    records=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='technique_result'AND head_epoch=%s",
        (row['id'],row['head_epoch'])).fetchall()
    by_id={};verified={}
    for record in records:
        content=record['content'];ident=content.get('comparison_id')
        require(ident in expected and ident not in by_id and record['workspace_id']==row['workspace_id']
                and content.get('status')=='verified'and digest(content)==record['content_sha256'],
                'FINAL_CANONICAL_TECHNIQUE_SET')
        actual=verify_comparison_record(conn,row,record)
        require(actual['dataset_digest']==matrix['dataset_digest']and actual['matrix_digest']==matrix['matrix_digest'],
                'FINAL_TECHNIQUE_SOURCE_CHANGED')
        by_id[ident]=record;verified[ident]=actual
    require(set(by_id)==expected,'FINAL_ALL_30_RESULTS_REQUIRED')
    return by_id,verified


def _attempt(conn,row,ident):
    value=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND campaign_id=%s',
        (ident,row['id'])).fetchone()
    require(value and value['status']=='completed','FINAL_ORIGINAL_TRAINING_REQUIRED')
    binding=value.get('execution_config')or value['config']
    checksum=value.get('execution_config_sha256')or value['config_sha256']
    require(digest(binding)==checksum,'FINAL_TRAINING_BINDING_CHANGED')
    return {**value,'config':binding,'config_sha256':checksum}


def _safety_inventory(conn,row,matrix,protocol):
    checksum=matrix['scientific_dependencies']['power_design']
    record=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='power_design'AND content_sha256=%s",
        (row['id'],checksum)).fetchone()
    require(record and record['head_epoch']==row['head_epoch']and record['workspace_id']==row['workspace_id']
        and digest(record['content'])==checksum,'FINAL_CANONICAL_POWER_DESIGN')
    authority,_=evidence._authority();request=evidence._proof(authority,record['content']['request_sha256'])
    require(request['critical_safety_inventory']['sha256']==protocol['safety_inventory_sha256'],
        'FINAL_SAFETY_INVENTORY_POWER_BINDING')
    inventory=evidence._proof(authority,protocol['safety_inventory_sha256'])
    cases=inventory['cases']
    require(inventory.get('schema_version')=='ltx-critical-safety-case-inventory-v1'
        and type(cases)is list and len(cases)==len(protocol['safety_case_ids'])
        and all(type(c)is dict and set(c)=={'case_id','case_digest'}for c in cases)
        and len({c['case_id']for c in cases})==len(cases)
        and {c['case_id']for c in cases}==set(protocol['safety_case_ids'])
        and all(evidence.curriculum.SHA.fullmatch(str(c.get('case_digest')))for c in cases),
        'FINAL_FROZEN_SAFETY_INVENTORY_CHANGED')
    return request['critical_safety_inventory']['sha256']


def metadata_plan(conn,row,*,matrix=None):
    """Derive a unique seed-42 winner and frozen final schedule without pixels."""
    core.require_current(conn,row);matrix_record=matrix or flow._matrix(conn,row);content=matrix_record['content']
    flow.scientific_scope(conn,row,matrix=matrix_record)
    cohort=conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s AND workspace_id=%s',
        (row['id'],row['workspace_id'])).fetchone()
    require(cohort and cohort['head_epoch']==row['head_epoch']and cohort['cohort_digest']==content['cohort_digest'],
            'FINAL_COHORT_CHANGED')
    inventory_record=evidence._ref(conn,row,content['final_protocol']['inventory'],kinds={'official_evaluation_inventory'})
    inventory=inventory_record['content']['publisher_inventory']
    require(inventory_record['content']['official_split']=='test'and inventory.get('media_accessed')is False,
            'FINAL_SEALED_METADATA_REQUIRED')
    require(cohort['split_sha256']==inventory_record['content']['inventory_digest']
            and cohort['groups_digest']==digest(cohort['group_records']),'FINAL_COHORT_SOURCE_CHANGED')
    from .model_lab_power_registration import publisher_group_identity
    from ml.ltx_lab import kubric_official as official
    require(all(group['source_fingerprint']==publisher_group_identity(inventory['source']['sha256'],
        official.tiny.REPOSITORY_REVISION,group['source_group_id'])for group in cohort['group_records']),
        'FINAL_PUBLISHER_GROUP_BINDING')
    settings=evidence._ref(conn,row,content['inference_settings'],kinds={'inference_settings'})['content']
    local_matrix={**content,'inference_settings_digest':settings['settings_digest'],'generation_seeds':settings['generation_seeds']}
    protocol=_protocol(row,local_matrix,cohort,inventory)
    from .model_lab_campaign_safety import preflight as safety_preflight
    safety_preflight(conn,row,protocol)
    safety_inventory_digest=_safety_inventory(conn,row,content,protocol)
    records,results=_canonical_results(conn,row,content)
    screened={ident:value for ident,value in results.items()if ident.startswith('S')}
    require(len(screened)==24 and all(value.get('selection_split')=='validation'
        and type(value.get('primary_gain'))in{int,float}and math.isfinite(value['primary_gain'])for value in screened.values()),
        'FINAL_VALIDATION_ONLY_SELECTION')
    winner=min(screened,key=lambda ident:(-screened[ident]['primary_gain'],ident));selected=screened[winner]
    attempt=_attempt(conn,row,selected['attempt_id'])
    require(attempt['comparison_id']==winner and attempt['config']['native_config']['recipe']['training_seed']==42
            and evidence.curriculum.SHA.fullmatch(str(selected.get('candidate_digest'))),'FINAL_ORIGINAL_SEED42_CANDIDATE')
    repeat_lineage={}
    for ident,seed in [('R01',43),('R02',44)]:
        result=results[ident];repeat=_attempt(conn,row,result['attempt_id'])
        native=repeat['config']['native_config'];choice=repeat['config']['selected_from_validation']
        require(choice['trial_id']==winner and native['trial_id']==winner
                and native['recipe']['training_seed']==seed and result['selection_split']=='validation',
                'FINAL_REPETITION_LINEAGE')
        repeat_lineage[ident]={'attempt_id':repeat['id'],'run_id':repeat['run_id'],'training_seed':seed,
            'candidate_digest':result['candidate_digest'],'record_sha256':records[ident]['content_sha256']}
    selection={'schema_version':SCHEMA+'-selection','campaign_id':row['id'],'workspace_id':row['workspace_id'],
        'head_epoch':row['head_epoch'],'dataset_digest':content['dataset_digest'],'matrix_digest':content['matrix_digest'],
        'selection_rule':campaign_matrix.SELECTION_RULE,'selection_split':'validation','selected_trial':winner,
        'source_run_id':attempt['run_id'],'source_attempt_id':attempt['id'],'native_action_id':attempt['native_action_id'],
        'candidate_digest':selected['candidate_digest'],'selected_recipe_digest':attempt['config']['recipe_digest'],
        'training_seed':42,'primary_validation_gain':selected['primary_gain'],
        'all_technique_records':{ident:record['content_sha256']for ident,record in sorted(records.items())},
        'critical_safety_inventory_digest':safety_inventory_digest,
        'repeat_lineage':repeat_lineage,'heldout_used_for_selection':False}
    return {'selection':selection,'protocol':protocol,'cohort':cohort,
        'inventory':inventory,'inventory_reference':protocol['inventory'],'matrix_record':matrix_record}


def create(conn,request,campaign_id,body):
    try:return _create(conn,request,campaign_id,body)
    except HTTPException:raise
    except(ValueError,KeyError,TypeError,StopIteration,OSError):
        fail(409,'model_lab_final_unverified','The complete canonical validation results, frozen final protocol or original authority cannot be verified.')


def _create(conn,request,campaign_id,body):
    """HTTP supplies stable IDs and narrower budgets, never a candidate or path."""
    user,workspace=lab.scope(conn,request,write=True)
    from .teams import require_stepup
    require_stepup(conn,user)
    if not(type(body)is dict and set(body)=={'request_id','matrix_digest','budget'}
        and type(body['request_id'])is str and type(body['matrix_digest'])is str
        and core.ID.fullmatch(str(body['request_id']))and evidence.curriculum.SHA.fullmatch(str(body['matrix_digest']))):
        fail(422,'model_lab_final_request','Use only stable request/matrix IDs and bounded budgets.')
    key=request.headers.get('idempotency-key','')
    if not core.ID.fullmatch(key):fail(422,'idempotency_key_required','Use one stable Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('campaign-execution:'+workspace['id'],))
    request_hash=digest({'campaign_id':campaign_id,'workspace_id':workspace['id'],**body})
    previous=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE(operator_id=%s AND idempotency_key=%s)OR(workspace_id=%s AND request_id=%s)FOR UPDATE',
        (user['user_id'],key,workspace['id'],body['request_id'])).fetchall()
    if previous:
        require(len(previous)==1 and previous[0]['request_hash']==request_hash
            and previous[0]['operator_id']==user['user_id']and previous[0]['idempotency_key']==key
            and previous[0]['config'].get('operation')=='final_heldout','FINAL_IDEMPOTENCY_CONFLICT')
        return flow._public(conn,previous[0])
    row=core._find(conn,campaign_id,workspace['id']);plan=metadata_plan(conn,row)
    matrix=plan['matrix_record']['content'];protocol=plan['protocol'];budget=flow._budget(body['budget'])
    require(body['matrix_digest']==matrix['matrix_digest']and all(budget[k]<=protocol['budget'][k]for k in budget),
            'FINAL_FROZEN_BUDGET_CHANGED')
    required=deepcopy(protocol);required['budget']=budget
    settings=evidence._ref(conn,row,matrix['inference_settings'],kinds={'inference_settings'})['content']
    _protocol(row,{**matrix,'final_protocol':required,'inference_settings_digest':settings['settings_digest'],
        'generation_seeds':settings['generation_seeds']},plan['cohort'],plan['inventory'])
    # Never reset the campaign's original allocation when entering the final stage.
    reservations=conn.execute('SELECT budget FROM model_lab_campaign_reservations WHERE campaign_id=%s',(campaign_id,)).fetchall()
    require(all(sum(r['budget'][k]for r in reservations)+budget[k]<=matrix['campaign_budget'][k]for k in budget),
            'FINAL_CUMULATIVE_CAMPAIGN_BUDGET')
    require(not conn.execute('SELECT id FROM model_lab_campaign_attempts WHERE campaign_id=%s AND comparison_id=%s',
        (campaign_id,FINAL_SLOT)).fetchone(),'FINAL_ORIGINAL_STATUS_ONLY')
    selected=_record(conn,row,'final_selection',FINAL_SLOT,{'status':'verified',**plan['selection']},operator_id=user['user_id'])
    admitted=now();dispatch=flow.dispatch_profile()
    _,caps_sha=flow.server_caps()
    scientific=flow.scientific_scope(conn,row,matrix=plan['matrix_record'])
    original=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',
        (plan['selection']['source_run_id'],)).fetchone()
    require(original and digest(original['config'])==original['config_sha256'],'FINAL_TRAINING_RUN_CHANGED')
    from .model_lab_production import runtime_device
    require(runtime_device(matrix['serving_runtime'])==dispatch['value']['device']
        and dispatch['value']['device']in matrix['execution_envelope']['physical_devices'],'FINAL_SERVING_DEVICE_CHANGED')
    config={'schema_version':SCHEMA,'operation':'final_heldout','campaign_id':campaign_id,'head_epoch':row['head_epoch'],
        'dataset_digest':matrix['dataset_digest'],'matrix_digest':matrix['matrix_digest'],
        'device':dispatch['value']['device'],'budget':budget,'runtime':deepcopy(original['config']['runtime']),
        'server_caps_sha256':caps_sha,'pair_budget':deepcopy(matrix['pair_budget']),
        'full_training_input_snapshot_bytes':matrix['full_training_input_snapshot_bytes'],
        'scientific_scope':scientific,'agents':__import__('services.model_lab.roles',fromlist=['manifest']).manifest('campaign-v1'),
        'native_profile_sha256':dispatch['raw_sha256'],'agent_capability_id':'text-qwen35-9b',
        'serving_runtime':deepcopy(matrix['serving_runtime']),'serving_authority_sha256':matrix['serving_authority_sha256'],
        'inference_settings':deepcopy(matrix['inference_settings']),'final_protocol':protocol,
        'selection_reference':{'evidence_id':selected['id'],'digest':selected['content_sha256']},
        'cohort_digest':plan['cohort']['cohort_digest'],'inventory_reference':protocol['inventory'],
        'admitted_at':admitted.isoformat(),'execution_expires_at':(admitted+timedelta(seconds=budget['max_wall_seconds'])).isoformat(),
        'quality_qualified':False,'release_qualified':False}
    if 'endpoint_protocol'in matrix:
        config.update(endpoint_protocol=deepcopy(matrix['endpoint_protocol']),
            statistical_protocol_sha256=matrix['statistical_protocol_sha256'])
    ident=uid('campaign_run');run=conn.execute('INSERT INTO model_lab_campaign_runs(id,campaign_id,workspace_id,operator_id,session_hash,head_epoch,request_id,idempotency_key,request_hash,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
        (ident,campaign_id,workspace['id'],user['user_id'],user['token_hash'],row['head_epoch'],body['request_id'],key,request_hash,jsonb(config),digest(config))).fetchone()
    native_ops=2*len(protocol['schedule'])+len(protocol['safety_case_ids'])
    conn.execute('INSERT INTO model_lab_campaign_reservations(run_id,campaign_id,head_epoch,matrix_digest,budget,planned_native_operations)VALUES(%s,%s,%s,%s,%s,%s)',
        (ident,campaign_id,row['head_epoch'],matrix['matrix_digest'],jsonb(budget),native_ops))
    schedule=[{**case,'variant':variant}for case in protocol['schedule']for variant in ['baseline','candidate']]
    comparison={'id':FINAL_SLOT,'techniques':['T9'],'recipe_digest':plan['selection']['selected_recipe_digest'],
        'native_config':None,'inference_schedule':schedule,'selected_from_validation':deepcopy(plan['selection'])}
    conn.execute('INSERT INTO model_lab_campaign_attempts(id,run_id,campaign_id,comparison_id,ordinal,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
        (uid('campaign_attempt'),ident,campaign_id,FINAL_SLOT,0,jsonb(comparison),digest(comparison)))
    flow._event(conn,run,'master','final_selection_frozen_before_test',{'selected_trial':plan['selection']['selected_trial'],
        'selection_digest':selected['content_sha256'],'minimum_matched_pairs':len(protocol['schedule']),'test_media_opened':False})
    return flow._public(conn,run)


def _current(conn,run,*,lock=True):
    current=flow.authority(conn,run,lock=lock)
    require(current['config'].get('operation')=='final_heldout'and digest(current['config'])==current['config_sha256'],
        'FINAL_ACTIVE_AUTHORITY_REQUIRED')
    row=core._find(conn,current['campaign_id'],current['workspace_id'],lock=lock)
    selection=evidence._ref(conn,row,current['config']['selection_reference'],kinds={'final_selection'})
    require(selection['content']['training_seed']==42 and selection['content']['heldout_used_for_selection']is False,
        'FINAL_SELECTION_CHANGED')
    return current,row,selection


def source_training(conn,run):
    """Historical training proof, authorized by the active final run."""
    current,row,selected=_current(conn,run)
    return _source_training(conn,current,row,selected)


def _source_training(conn,current,row,selected):
    selection=selected['content']
    attempt=_attempt(conn,row,selection['source_attempt_id'])
    source=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(selection['source_run_id'],)).fetchone()
    require(source and source['campaign_id']==row['id']and source['head_epoch']==row['head_epoch']
        and digest(source['config'])==source['config_sha256']and attempt['run_id']==source['id']
        and source['config']['matrix_digest']==current['config']['matrix_digest'],'FINAL_SOURCE_TRAINING_CHANGED')
    from services.model_lab import campaign_native
    dispatch=conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s AND run_id=%s AND attempt_id=%s',
        (attempt['native_action_id'],source['id'],attempt['id'])).fetchone()
    require(dispatch and dispatch['status']=='completed'and digest(dispatch['receipt'])==dispatch['receipt_sha256'],
        'FINAL_CANONICAL_TRAINING_DISPATCH')
    claims=campaign_native.verify_host_receipt(dispatch['receipt'],source,attempt)
    require(claims['adapter_sha256']==selection['candidate_digest'],'FINAL_CANDIDATE_CHANGED')
    return source,attempt


def _admit_read(conn,run):
    from ml.ltx_lab import kubric_official as official
    from .model_lab_power_registration import publisher_group_identity
    current,row,selection=_current(conn,run)
    previous=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
        (row['id'],'heldout_read_admission',current['id'])).fetchone()
    require(not previous,'FINAL_HELDOUT_ORIGINAL_STATUS_ONLY')
    inventory=evidence._ref(conn,row,current['config']['inventory_reference'],kinds={'official_evaluation_inventory'})['content']
    groups=inventory['publisher_inventory']['group_ids'];require(len(groups)==200,'FINAL_FULL_ARCHIVE_EXPOSURE_SCOPE')
    cohort=conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s',(row['id'],)).fetchone()
    require(cohort and cohort['cohort_digest']==current['config']['cohort_digest'],'FINAL_COHORT_CHANGED')
    previous_exposures=conn.execute('SELECT * FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s',
        (row['workspace_id'],row['dataset_id'])).fetchall()
    require(not set(groups)&{r['source_group_id']for r in previous_exposures},'FINAL_STAGE_COHORT_ALREADY_EXPOSED')
    content={'schema_version':'ltx-canonical-heldout-read-admission-v1','run_id':current['id'],
        'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':row['head_epoch'],
        'official_evaluation_manifest_digest':inventory['inventory_digest'],'group_ids':groups,
        'cohort_digest':cohort['cohort_digest'],'selection_digest':selection['content_sha256'],
        'matrix_digest':current['config']['matrix_digest'],'recorded_before_read':True}
    flow.reserve_storage(conn,current,'final-sealed-import',official.CAPS['retained_bytes'],
        {'inventory_digest':inventory['inventory_digest'],'all_exposed_groups':groups,'archive_scope':'all200publisher_test_groups'})
    record=_record(conn,row,'heldout_read_admission',current['id'],content,operator_id=current['operator_id'])
    for group in groups:
        fingerprint=publisher_group_identity(inventory['publisher_inventory']['source']['sha256'],official.tiny.REPOSITORY_REVISION,group)
        conn.execute('INSERT INTO model_lab_heldout_exposures(workspace_id,dataset_id,source_group_id,source_fingerprint,campaign_id,cohort_digest,exposure_receipt_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
            (row['workspace_id'],row['dataset_id'],group,fingerprint,row['id'],cohort['cohort_digest'],record['content_sha256']))
    flow._event(conn,current,'evaluation_verifier','heldout_exposure_committed_before_import',
        {'admission_digest':record['content_sha256'],'all_groups_spent':len(groups),'test_media_opened':False})
    return current,row,record


def _admission_callback(run,record):
    def authorize_test(*,official_evaluation_manifest_digest,group_ids):
        with transaction()as conn:
            current,row,_=_current(conn,run)
            actual=_bound_record(conn,row,'heldout_read_admission',current['id'])
            require(actual['content_sha256']==record['content_sha256']
                and official_evaluation_manifest_digest==actual['content']['official_evaluation_manifest_digest']
                and group_ids==actual['content']['group_ids'],'FINAL_IMPORTER_ADMISSION_CHANGED')
            exposed=conn.execute('SELECT * FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s AND campaign_id=%s',
                (row['workspace_id'],row['dataset_id'],row['id'])).fetchall()
            require(len(exposed)==len(group_ids)and {v['source_group_id']for v in exposed}==set(group_ids)
                and all(v['exposure_receipt_sha256']==record['content_sha256']for v in exposed),'FINAL_EXPOSURE_COMMIT_REQUIRED')
            return {**actual['content'],'receipt_sha256':actual['content_sha256']}
    return authorize_test


def _post_open_audit(run,manifest,guard):
    """Hash already-opened publisher assets; no training pixels are reopened."""
    from ml.ltx_lab import kubric_official as official,kubric_validation_scope as paths
    authority,_=evidence._authority();root=Path(authority['dataset_roots']['official_evaluation'])
    manifest=official.verify_manifest(root,manifest['import_id'],expected_manifest_digest=manifest['manifest_digest'])
    require(manifest['official_split']=='test','FINAL_TEST_MANIFEST_REQUIRED')
    rows=[json.loads(line)for line in official.read_private(root/manifest['evaluation']['records_file']).splitlines()]
    fingerprints={};assets={}
    for row in rows:
        fingerprints[row['group_id']]=row['provenance']['metadata_sha256']
        scene=str(Path(row['video']).parent.parent/'metadata.json')
        assets[scene]=(official.CAPS['metadata_bytes'],row['provenance']['metadata_sha256'])
        for name in ['video','pose','reference']:
            assets[row[name]]=(official.CAPS['member_bytes'],row['provenance'][name+'_sha256'])
    descriptor=paths._root_descriptor(root);verified={}
    try:
        for name,(maximum,expected)in sorted(assets.items()):
            guard();_,actual=paths._read(root/name,maximum,private=True,content=False,root=root,root_fd=descriptor)
            require(actual==expected,'FINAL_ACTUAL_SOURCE_ASSET_CHANGED');verified[name]=actual
    finally:__import__('os').close(descriptor)
    from services.model_lab.campaign_native import load_profile,CONFIG_ENV
    profile=load_profile(__import__('os').environ[CONFIG_ENV])['value']
    overlap=official.audit_cross_import_overlap(profile['dataset_root'],profile['import_id'],profile['dataset_digest'],
        root,manifest['import_id'],manifest['manifest_digest'])
    import stat
    retained=0
    for path in root.rglob('*'):
        entry=path.lstat()
        require(stat.S_ISREG(entry.st_mode)or stat.S_ISDIR(entry.st_mode),'FINAL_SOURCE_STORAGE_TYPE')
        if stat.S_ISREG(entry.st_mode):retained+=entry.st_size
    require(retained<=official.CAPS['retained_bytes'],'FINAL_RETAINED_SOURCE_CAP')
    return {'schema_version':SCHEMA+'-source-audit','official_import_id':manifest['import_id'],
        'official_evaluation_manifest_digest':manifest['manifest_digest'],'records_sha256':manifest['evaluation']['sha256'],
        'all_group_ids':manifest['evaluation']['group_ids'],'actual_metadata_fingerprints':fingerprints,
        'actual_asset_files_verified':len(verified),'actual_asset_hashes_digest':digest(verified),
        'retained_source_bytes':retained,'retained_source_cap_bytes':official.CAPS['retained_bytes'],
        'overlap_audit':overlap,'hard_checks_passed':not overlap['scene_id_overlap']and not overlap['metadata_fingerprint_overlap']
            and overlap['exact_rgb_file_overlap_count']==0,
        'source_object_asset_independence_verified':False,'independent_source_and_timing_reviews_required':True,
        'near_match_reviews_required':overlap['perceptual_candidate_pairs']>0,
        'qualification_scope':'Actual source hashes only; human source/semantic/timing review remains mandatory.',
        'quality_qualified':False,'release_qualified':False}


def open_heldout(run,guard,*,importer=None):
    """Commit the irreversible all-group fence, then permit one real importer."""
    from ml.ltx_lab import kubric_official as official
    guard()
    with transaction()as conn:
        current,row,_=_current(conn,run)
        prior=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
            (row['id'],'heldout_read_admission',current['id'])).fetchone()
        if prior:
            # An authenticated completed import is observable without another
            # archive/asset read. Incomplete originals remain status-only.
            source=_bound_record(conn,row,'actual_final_source_audit',current['id'])
            require(source['content']['admission_digest']==prior['content_sha256']
                and digest(prior['content'])==prior['content_sha256'],'FINAL_ORIGINAL_IMPORT_UNCERTAIN')
            return {'audit_id':source['id'],'audit_digest':source['content_sha256'],
                'official_import_id':source['content']['official_import_id'],'observed_original':True}
    # Resolve local dependencies before spending the cohort; no test content is
    # opened here. Exposure still commits before the importer is invoked.
    from services.model_lab.campaign_native import load_profile,CONFIG_ENV
    profile=load_profile(__import__('os').environ[CONFIG_ENV])['value']
    authority,_=evidence._authority();root=Path(authority['dataset_roots']['official_evaluation'])
    ffprobe=Path(profile['ffmpeg']).with_name('ffprobe')
    require(ffprobe.is_file()and ffprobe.resolve()==ffprobe,'FINAL_FFPROBE_REQUIRED')
    with transaction()as conn:current,row,record=_admit_read(conn,run)
    # The transaction has committed before even calling an injected importer.
    guard();authorize=_admission_callback(run,record)
    try:
        manifest=(importer or official.import_sealed_test)(root,authorize_test=authorize,
            training_root=profile['dataset_root'],training_import_id=profile['import_id'],
            training_manifest_digest=profile['dataset_digest'],ffmpeg=profile['ffmpeg'],ffprobe=str(ffprobe),workers=2,
            progress=lambda *_:guard())
        guard();source=_post_open_audit(run,manifest,guard)
        require(source['hard_checks_passed'],'FINAL_SOURCE_OVERLAP_BLOCKS_EVALUATION')
        with transaction()as conn:
            current,row,_=_current(conn,run)
            require(manifest['canonical_read_admission']['receipt_sha256']==record['content_sha256']
                and source['all_group_ids']==record['content']['group_ids'],'FINAL_POST_OPEN_ADMISSION_CHANGED')
            source.update(run_id=current['id'],campaign_id=row['id'],workspace_id=row['workspace_id'],
                head_epoch=row['head_epoch'],cohort_digest=current['config']['cohort_digest'],
                admission_digest=record['content_sha256'],status='verified_fingerprint_checks')
            result=_record(conn,row,'actual_final_source_audit',current['id'],source,operator_id=current['operator_id'])
            return {'audit_id':result['id'],'audit_digest':result['content_sha256'],'official_import_id':manifest['import_id']}
    except BaseException as error:
        # The exposure marker remains spent, even if authorization or import
        # fails before a body can be read. No fresh callback is auto-created.
        try:
            with transaction()as conn:
                row=core._find(conn,run['campaign_id'],run['workspace_id'])
                _record(conn,row,'heldout_read_admission','failure-'+run['id'],
                    {'schema_version':SCHEMA+'-read-failure','run_id':run['id'],'admission_digest':record['content_sha256'],
                     'error_class':type(error).__name__,'status_only':True,'cohort_remains_spent':True},operator_id=run['operator_id'])
        except Exception:pass
        raise


def resolve_sample(conn,run,sample_id):
    current,row,_=_current(conn,run)
    audit_record=_bound_record(conn,row,'actual_final_source_audit',current['id']);source=audit_record['content']
    require(source['hard_checks_passed']is True and sample_id in{case['sample_id']for case in current['config']['final_protocol']['schedule']},
        'FINAL_FROZEN_SAMPLE_REQUIRED')
    from ml.ltx_lab import kubric_official as official
    authority,_=evidence._authority();root=Path(authority['dataset_roots']['official_evaluation'])
    manifest=official.verify_manifest(root,source['official_import_id'],
        expected_manifest_digest=source['official_evaluation_manifest_digest'])
    rows=[json.loads(line)for line in official.read_private(root/manifest['evaluation']['records_file']).splitlines()]
    found=[value for value in rows if value['sample_id']==sample_id and value['split']=='test']
    require(len(found)==1 and found[0]['provenance']['metadata_sha256']==source['actual_metadata_fingerprints'][found[0]['group_id']],
        'FINAL_SAMPLE_SOURCE_CHANGED')
    return {**found[0],'_source_root':str(root),'_final_source_audit_digest':audit_record['content_sha256']}


def resolve_final_evaluation(conn,row,run_id,*,lock=True):
    """Historical final evidence lookup; final-run work need no longer be active."""
    core.require_current(conn,row,lock=lock)
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (run_id,row['id'],row['workspace_id'])).fetchone()
    require(run and run['head_epoch']==row['head_epoch']and digest(run['config'])==run['config_sha256']
        and run['config'].get('operation')=='final_heldout'and run['status']in{'running','blocked','completed'},'FINAL_CANONICAL_RUN_REQUIRED')
    attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s AND comparison_id=%s',
        (run_id,FINAL_SLOT)).fetchone()
    require(attempt and attempt['status']in{'awaiting_evaluation','completed'}
        and digest(attempt['config'])==attempt['config_sha256']and attempt['config']['native_config']is None,'FINAL_NO_OPTIMIZER_RUN_REQUIRED')
    selection=evidence._ref(conn,row,run['config']['selection_reference'],kinds={'final_selection'})
    cohort=conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s',(row['id'],)).fetchone()
    source=_bound_record(conn,row,'actual_final_source_audit',run_id)
    admission=_bound_record(conn,row,'heldout_read_admission',run_id)
    require(source['content']['admission_digest']==admission['content_sha256']
        and source['content']['hard_checks_passed']is True and cohort['cohort_digest']==run['config']['cohort_digest']
        and admission['content']['selection_digest']==selection['content_sha256'],'FINAL_SOURCE_CUSTODY_CHANGED')
    _source_training(conn,run,row,selection)
    return {'run':run,'attempt':attempt,'selection':selection,'cohort':cohort,
        'actual_source_audit':source,'read_admission':admission,'expected_schedule':deepcopy(run['config']['final_protocol']['schedule']),
        'candidate_digest':selection['content']['candidate_digest']}


def dispatch(run,guard,*,importer=None,pairs=None):
    """Concrete heldout import and existing canonical paired-video execution.

    Safety inventory and genuine independent assessments are retained as
    required work for the typed final evaluator; they are never model verdicts.
    """
    open_heldout(run,guard,importer=importer)
    guard()
    with transaction()as conn:
        current,row,_=_current(conn,run)
        attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s AND comparison_id=%s',
            (current['id'],FINAL_SLOT)).fetchone()
        require(attempt and attempt['status']=='pending'and attempt['config']['native_config']is None
                and digest(attempt['config'])==attempt['config_sha256'],'FINAL_ORIGINAL_STATUS_ONLY')
        # Commit a once-only inference intent before the first model parent.
        conn.execute("UPDATE model_lab_campaign_attempts SET status='running',started_at=now(),updated_at=now()WHERE id=%s",(attempt['id'],))
    if pairs is None:
        from services.model_lab.campaign_pairs import execute_schedule
        pairs=execute_schedule
    output=pairs(run,attempt,guard)
    guard()
    with transaction()as conn:
        current,_,_=_current(conn,run)
        conn.execute("UPDATE model_lab_campaign_attempts SET status='awaiting_evaluation',updated_at=now()WHERE id=%s AND status='running'",(attempt['id'],))
        flow._event(conn,current,'evaluation_verifier','final_outputs_awaiting_actual_measurements',
            {'matched_pairs':output['matched_pairs'],'safety_inventory_cases':len(current['config']['final_protocol']['safety_case_ids']),
             'minimum_independent_reviewers':current['config']['final_protocol']['minimum_independent_reviewers'],
             'model_verdict_does_not_qualify':True},attempt)
    return {'schema_version':SCHEMA+'-dispatch','inference_receipt':output,'optimizer_executed':False,
            'critical_safety_results_verified':False,'human_reviews_supplied':0,'quality_qualified':False,'release_qualified':False}
