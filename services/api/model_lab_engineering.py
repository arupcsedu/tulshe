"""Local-only projection of authentic engineering actions and exact resume scope.

This bridge is deliberately distinct from scientific execution admission. No
HTTP route accepts these paths. Reading receipts never submits another model.
"""
from pathlib import Path
from . import model_lab_curriculum as core
from .db import audit,digest,jsonb,uid
from .errors import fail


def require(value,code):
    if not value:raise ValueError(code)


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
    from ml.ltx_lab.kubric_command_evaluation import qualification_for_registration
    qualification=qualification_for_registration(report)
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
