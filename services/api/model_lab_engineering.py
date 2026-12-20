"""Local-only projection of authentic engineering actions and exact resume scope.

This bridge is deliberately distinct from scientific execution admission. No
HTTP route accepts these paths. Reading receipts never submits another model.
"""
from pathlib import Path
import hashlib
import json
import math
from . import model_lab_curriculum as core
from .db import audit,digest,jsonb,uid
from .errors import fail


def require(value,code):
    if not value:raise ValueError(code)


def register_host_result_from_files(conn,campaign_id,result_path,profile_path,*,workspace_id,operator_id,
        expected_result_sha256,expected_profile_sha256,expected_head_epoch,expected_campaign_config_sha256):
    """Append an authentic host engineering result, without scientific authority.

    Local operator use only. The host verifier authenticates its original signed
    intent/receipt, child, configuration, adapter and drained custody; it does not
    convert the host proof into the older probe schema or dispatch any work.
    """
    from .model_lab_engineering_calibration import verify_engineering_result
    from .model_lab_campaign_evidence import _training_import_id
    from .model_lab_cohorts import _read
    row=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    registrar_source_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    require(type(expected_head_epoch)is int and expected_head_epoch==row['head_epoch']
        and expected_campaign_config_sha256==row['config_sha256'],'HOST_ENGINEERING_CAMPAIGN_SNAPSHOT')
    require(all(type(value)is str and core.definitions.SHA.fullmatch(value)for value in
        [expected_result_sha256,expected_profile_sha256,expected_campaign_config_sha256]),'HOST_ENGINEERING_PINS')
    result,result_sha=core._private_record(result_path)
    profile,profile_sha=core._private_record(profile_path)
    require(result_sha==expected_result_sha256 and profile_sha==expected_profile_sha256,'HOST_ENGINEERING_FILE_PIN')
    imported=[receipt['content']for receipt in core._receipts(conn,campaign_id)
        if receipt['kind']=='dataset_import'and receipt['source']=='importer']
    require(len(imported)==1,'HOST_ENGINEERING_IMPORT_REQUIRED')
    imported=imported[0]
    require(profile.get('dataset_digest')==imported['manifest_digest']
        and profile.get('import_id')==_training_import_id(imported,profile['dataset_root']),
        'HOST_ENGINEERING_IMPORT_LINEAGE')
    verified=verify_engineering_result(result,profile_path=profile_path)
    require(verified['dataset_digest']==imported['manifest_digest'] and verified['profile_sha256']==profile_sha
        and verified['engineering_only']is True and all(verified[key]is False for key in
        ['scientific_training_admitted','techniques_completed','quality_qualified','release_qualified']),
        'HOST_ENGINEERING_SCOPE')
    execution=result['execution'];configuration=verified['configuration'];resources=verified['measured_resources']
    positive=lambda value:type(value)in{int,float}and math.isfinite(value)and value>0
    require(type(execution.get('updates'))is int and 0<execution['updates']<=2000
        and type(execution.get('new_updates'))is int and 0<execution['new_updates']<=execution['updates']
        and execution.get('all_finite')is True and positive(execution.get('adapter_delta_l2'))
        and type(execution.get('trainable_parameters'))is int and execution['trainable_parameters']>0
        and type(execution.get('grad_norms'))is list and len(execution['grad_norms'])==execution['new_updates']
        and all(positive(value)for value in execution['grad_norms'])
        and type(execution.get('peak_vram_bytes'))is int and 0<execution['peak_vram_bytes']<=80*1024**3,
        'HOST_ENGINEERING_FINITE_UPDATES')
    records_raw=_read(Path(result['intent_path']).parent/'records.json',limit=8*1024**2)
    require(hashlib.sha256(records_raw).hexdigest()==verified['proof_sha256']['inputs/records.json'],
        'HOST_ENGINEERING_RECORDS_PIN')
    # The host verifier already required these bytes to be canonical packed
    # JSON before authenticating the signed records/configuration digest.
    records=json.loads(records_raw)
    require(type(records)is list and len(records)>0 and digest(records)==configuration['records_digest'],
        'HOST_ENGINEERING_RECORDS')
    pipeline=resources['pipeline_wall_seconds'];reserved=resources['allocated_gpu_seconds']
    require(positive(resources['executor_wall_seconds']) and (pipeline is None or positive(pipeline))
        and (reserved is None or positive(reserved)),'HOST_ENGINEERING_MEASUREMENTS')
    contract=verified['coverage'].get('measurement_contract',{})
    measurements={'elapsed_seconds':resources['executor_wall_seconds'],
        'peak_vram_bytes':execution['peak_vram_bytes'],'pipeline_wall_seconds':pipeline,
        'reserved_gpu_seconds':reserved,'pipeline_scope':contract.get('pipeline_wall_seconds'),
        'reserved_gpu_scope':verified['gpu_measurement_scope'],'input_records':len(records),
        'source_kind':'signed_host_engineering_result'}
    content={'status':'verified','source_kind':'signed_host_engineering_result',
        'dataset_digest':verified['dataset_digest'],'campaign_id':row['id'],'head_epoch':row['head_epoch'],
        'campaign_config_sha256':row['config_sha256'],'profile_sha256':profile_sha,'result_sha256':result_sha,
        'registrar_source_sha256':registrar_source_sha,
        'intent_sha256':verified['intent_sha256'],'proof_sha256':verified['host_receipt_sha256'],
        **{key:result[key]for key in ['config_digest','image_digest','executor_digest','engine_digest',
            'device','gpu_uuid','native_action_id','recipe_digest','matrix_digest']},
        'trial_id':configuration['trial_id'],'records_digest':configuration['records_digest'],
        'updates':execution['updates'],'new_updates':execution['new_updates'],'measurements':measurements,
        'coverage_digest':verified['coverage_digest'],'coverage':verified['coverage'],
        'production_qualified':False,'matrix_completed':False,'budget_qualified':False,
        'quality_qualified':False,'release_qualified':False,'scientific_training_admitted':False}
    require(core._private_record(result_path)[1]==result_sha and core._private_record(profile_path)[1]==profile_sha
        and _read(Path(result['intent_path']).parent/'records.json',limit=8*1024**2)==records_raw,
        'HOST_ENGINEERING_FILES_CHANGED')
    current=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    require(current['head_epoch']==expected_head_epoch and current['config_sha256']==expected_campaign_config_sha256
        and hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==registrar_source_sha,
        'HOST_ENGINEERING_AUTHORITY_CHANGED')
    slot='host-engineering:'+str(content['device'])+':'+content['native_action_id']
    receipts=core._receipts(conn,campaign_id)
    previous=[receipt for receipt in receipts if receipt['kind']=='resource_profile'and
        (receipt['slot']==slot or receipt['content'].get('proof_sha256')==content['proof_sha256']
        or receipt['content'].get('native_action_id')==content['native_action_id'])]
    require(not previous or len(previous)==1 and previous[0]['slot']==slot
        and previous[0]['source']=='native_controller'and previous[0]['content_sha256']==digest(content),
        'HOST_ENGINEERING_IMMUTABLE_CONFLICT')
    if not previous:
        conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,'resource_profile',%s,'native_controller',%s,%s)",
            (uid('curriculum_receipt'),row['id'],slot,jsonb(content),digest(content)))
        audit(conn,workspace_id,operator_id,'model_lab.host_engineering_registered',row['id'],
            {'host_receipt_sha256':verified['host_receipt_sha256'],'result_sha256':result_sha,
             'native_action_id':content['native_action_id'],'scientific_training_admitted':False})
    return {'slot':slot,'content_sha256':digest(content),'native_action_id':content['native_action_id'],
        'measurements':measurements,'new_updates':content['new_updates'],'budget_qualified':False,
        'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}


def register_resume_from_files(conn,campaign_id,plan_path,comparison_path,*,workspace_id,operator_id,
                               expected_plan_sha256,expected_comparison_sha256,profile_id):
    row=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    from infra.gpu import ltx_resume_compare as comparator
    plan=comparator.validate_plan(plan_path,expected_plan_sha256)
    require(Path(plan['host_probe_root']).resolve()==Path(plan['host_probe_root']),'RESUME_REGISTRATION_ROOT')
    saved,saved_sha=core._private_record(comparison_path)
    require(saved_sha==expected_comparison_sha256,'RESUME_REGISTRATION_COMPARISON_HASH')
    # This imports CPU Torch only after every retained checkpoint was hashed.
    # The comparator uses weights_only=True and verifies CUDA is uninitialized.
    actual=comparator.compare(plan['host_probe_root'],plan_path,expected_plan_sha256,profile_id)
    require(actual==saved and actual.get('passed')is True and all(type(v)is bool and v for v in actual['checks'].values()),
            'RESUME_REGISTRATION_STATE_MISMATCH')
    profile=next(item for item in plan['profiles']if item['id']==profile_id);config=profile['config']
    imported=next(r['content']for r in core._receipts(conn,campaign_id)if r['kind']=='dataset_import')
    require(config['dataset_digest']==imported['manifest_digest']and actual['physical_device']==config['physical_device'],
            'RESUME_REGISTRATION_DATASET_DEVICE')
    content={'status':'verified','scope':'cooperative-flushed-midpoint-exact-state-only',
        'dataset_digest':config['dataset_digest'],'config_digest':config['config_digest'],'recipe_digest':config['recipe_digest'],
        'records_digest':config['records_digest'],'training_seed':config['recipe']['training_seed'],
        'deterministic_policy':config['deterministic_policy'],'physical_device':plan['device'],'gpu_uuid':plan['gpu_uuid'],
        'runtime':{key:plan[key]for key in('image_digest','executor_digest','engine_digest')},
        'plan_sha256':expected_plan_sha256,'comparison_sha256':saved_sha,'profile_id':profile_id,
        'intent_sha256':actual['intent_sha256'],'receipt_sha256':actual['receipt_sha256'],'checks':actual['checks'],
        'interrupted_midpoint_manifest_sha256':actual['interrupted_midpoint_manifest_sha256'],
        'crash_or_power_loss_qualified':False,'global_resume_qualified':False,'quality_qualified':False,'techniques_completed':False}
    _record(conn,row,'resume_qualification',profile_id,content,operator_id,expected_plan_sha256,saved_sha)
    root=Path(plan['host_probe_root']);op=profile['operations']['interrupted']
    interrupted=comparator.inspect_operation(root,op,'interrupted',profile,plan)
    interruption={'status':'verified','dataset_digest':config['dataset_digest'],'config_digest':config['config_digest'],
        'recipe_digest':config['recipe_digest'],'physical_device':plan['device'],'native_action_id':interrupted['native_action_id'],
        'intent_sha256':interrupted['intent_sha256'],'receipt_sha256':interrupted['receipt_sha256'],
        'committed_updates':2,'native_terminal':'expected_failed_interruption','drained_restored':True,
        'comparison_sha256':saved_sha,'techniques_completed':False,'quality_qualified':False}
    _record(conn,row,'engineering_interruption',interrupted['native_action_id'],interruption,operator_id,expected_plan_sha256,saved_sha)
    return {'profile_id':profile_id,'content_sha256':digest(content),'scope':content['scope'],'global_resume_qualified':False}


def _record(conn,row,kind,slot,content,operator,authority_sha,proof_sha):
    previous=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind=%s AND slot=%s',
                          (row['id'],kind,slot)).fetchone()
    if previous:
        require(previous['content_sha256']==digest(content),'ENGINEERING_IMMUTABLE_CONFLICT');return previous
    return conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
        (uid('engineering'),row['id'],row['workspace_id'],row['head_epoch'],kind,slot,authority_sha,proof_sha,jsonb(content),digest(content),operator)).fetchone()


def register_queue_from_file(conn,campaign_id,index_path,*,workspace_id,operator_id,expected_sha256):
    """Project the complete pinned batch transactionally without broadening it."""
    row=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    value,index_sha=core._private_record(index_path)
    require(index_sha==expected_sha256 and type(value)is dict and set(value)=={'schema_version','device','completed','resumes'}
            and value['schema_version']=='ltx-engineering-queue-registration-v1'
            and type(value['device'])is int and value['device']in{0,4}
            and type(value['completed'])is list and len(value['completed'])<=128
            and type(value['resumes'])is list and len(value['resumes'])<=5,'ENGINEERING_QUEUE_INDEX')
    actions=set();updates=0
    for case in value['completed']:
        require(type(case)is dict and set(case)=={'intent_path','intent_sha256','receipt_path','receipt_sha256'},'ENGINEERING_QUEUE_CASE')
        intent,intent_sha=core._private_record(case['intent_path']);receipt,receipt_sha=core._private_record(case['receipt_path'])
        require(intent_sha==case['intent_sha256']and receipt_sha==case['receipt_sha256']
                and intent['device']==value['device']and intent['native_action_id']not in actions,'ENGINEERING_QUEUE_PINS')
        actions.add(intent['native_action_id'])
        core.register_native_profile_from_files(conn,campaign_id,case['intent_path'],case['receipt_path'],workspace_id=workspace_id,operator_id=operator_id)
        updates+=receipt['qualification'].get('new_updates',receipt['qualification']['updates'])
    qualified=[]
    for case in value['resumes']:
        require(type(case)is dict and set(case)=={'plan_path','plan_sha256','comparison_path','comparison_sha256','profile_id'},'ENGINEERING_QUEUE_RESUME')
        qualified.append(register_resume_from_files(conn,campaign_id,case['plan_path'],case['comparison_path'],workspace_id=workspace_id,operator_id=operator_id,
            expected_plan_sha256=case['plan_sha256'],expected_comparison_sha256=case['comparison_sha256'],profile_id=case['profile_id']))
        updates+=2
    require(core._private_record(index_path)[1]==index_sha,'ENGINEERING_QUEUE_INDEX_CHANGED')
    result={'completed_actions':len(actions),'cooperative_interrupted_actions':len(qualified),
        'native_actions':len(actions)+len(qualified),'new_optimizer_updates':updates,'resume_scopes':qualified,
        'device':value['device'],'scientific_training_admitted':False,'techniques_completed':False,'quality_qualified':False,'release_qualified':False}
    audit(conn,workspace_id,operator_id,'model_lab.engineering_queue_registered',campaign_id,{'index_sha256':index_sha,**result})
    return result


def summary(conn,row):
    profiles=[receipt['content']for receipt in core._receipts(conn,row['id'])if receipt['kind']=='resource_profile'
        and receipt['source']=='native_controller'and receipt['content'].get('status')=='verified']
    extra=conn.execute("SELECT kind,content,content_sha256 FROM model_lab_scientific_records WHERE campaign_id=%s AND head_epoch=%s AND kind IN('engineering_interruption','resume_qualification','metric_diagnostic')ORDER BY created_at,id",(row['id'],row['head_epoch'])).fetchall()
    actions=[{'native_action_id':value.get('native_action_id'),'physical_device':value.get('device'),
        'config_digest':value['config_digest'],'recipe_digest':value.get('recipe_digest'),
        'new_updates':value.get('new_updates',value['updates']),'state':'completed','scope':'engineering-resource-only'}for value in profiles]
    resumes=[];diagnostics=[]
    for record in extra:
        value=record['content']
        if record['kind']=='engineering_interruption':
            actions.append({'native_action_id':value['native_action_id'],'physical_device':value['physical_device'],
                'config_digest':value['config_digest'],'recipe_digest':value['recipe_digest'],
                'new_updates':value['committed_updates'],'state':'expected_failed_interruption','scope':'cooperative-checkpoint-only'})
        elif record['kind']=='resume_qualification':
            resumes.append({key:value[key]for key in('profile_id','scope','physical_device','config_digest','recipe_digest','training_seed','comparison_sha256','checks','global_resume_qualified')})
        else:
            qualification=value['qualification']
            diagnostics.append({'report_sha256':value['report_sha256'],'method_id':value['method_id'],
                'scope':qualification['scope'],'qualified':qualification['qualified'],'blockers':qualification['blockers'],
                'derived_metrics':qualification.get('derived_metrics',{}),'content_sha256':record['content_sha256']})
    devices=sorted({action['physical_device']for action in actions if type(action['physical_device'])is int})
    return {'actions':actions,'resume_scopes':resumes,'metric_diagnostics':diagnostics,
        'per_device':[{'physical_device':device,'native_operations':sum(action['physical_device']==device for action in actions),
            'new_optimizer_updates':sum(action['new_updates']for action in actions if action['physical_device']==device),
            'completed_resource_actions':sum(action['physical_device']==device and action['state']=='completed'for action in actions),
            'expected_failed_interruptions':sum(action['physical_device']==device and action['state']=='expected_failed_interruption'for action in actions)}for device in devices],
        'scientific_training_admitted':False,'techniques_completed':False,'quality_qualified':False,'release_qualified':False}


def public(conn,request,campaign_id):
    from . import model_lab as lab
    _,workspace=lab.scope(conn,request)
    row=core._find(conn,campaign_id,workspace['id'])
    return {'campaign_id':row['id'],'head_epoch':row['head_epoch'],**summary(conn,row)}


def register_camera_diagnostic_from_file(conn,campaign_id,path,*,workspace_id,operator_id,expected_sha256):
    """Keep actual failed evaluator evidence visible without qualifying it."""
    row=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    report,checksum=core._private_record(path,maximum=8*1024**2);require(checksum==expected_sha256,'CAMERA_DIAGNOSTIC_HASH')
    from .model_lab_camera_diagnostics import qualification as read_qualification
    qualification=read_qualification(report)
    imported=next(value['content']for value in core._receipts(conn,campaign_id)if value['kind']=='dataset_import')
    require(qualification['dataset_manifest_digest']==imported['manifest_digest'],'CAMERA_DIAGNOSTIC_DATASET')
    content={'status':'verified','dataset_digest':imported['manifest_digest'],'report_sha256':checksum,
        'method_id':report['method_id'],'report_schema_version':report['schema_version'],'policy_digest':report['policy_digest'],
        'source_sha256':report['source_sha256'],'qualification':qualification,
        'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}
    require(core._private_record(path,maximum=8*1024**2)[1]==checksum,'CAMERA_DIAGNOSTIC_CHANGED')
    record=_record(conn,row,'metric_diagnostic',checksum,content,operator_id,
        __import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest(),checksum)
    return {'evidence_id':record['id'],'content_sha256':digest(content),'qualified':qualification['qualified'],
            'primary_admission_granted':False}
