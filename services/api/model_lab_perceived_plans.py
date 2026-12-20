"""Original request-plan custody before scientific agent/native work.

Existing066 immutable server clocks and protected receipt inventory are reused.
No annotations, raw prompts, paths or keys enter public metadata. No external
approval, model work or qualification is created by this local adapter.
"""
from copy import deepcopy
import hashlib

from .db import digest,jsonb,uid,now
from . import model_lab_perceived_qualification as q,model_lab_endpoint_protocol as ep

SCHEMA='ltx-perceived-pre-native-plan-custody-v1'
PURPOSE='prospective_plan_custody'
# The pinned private LTX client accepts exactly 120 frames/5000ms. This first
# instrument profile cannot silently admit a different render timing scope.
NATIVE_GEOMETRY={'frame_count':120,'frame_rate':24}


def require(value,code):
    if not value:raise ValueError('PERCEIVED_PLAN_'+code)


def _parent(conn,row,ident,config_sha,*,lock=False):
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s'+(' FOR UPDATE'if lock else''),
        (ident,row['workspace_id'])).fetchone()
    require(parent and parent['operation']=='production_evaluation' and parent['config_sha256']==config_sha==digest(parent['config']),
        'ORIGINAL_PARENT_CONFIG')
    cfg=parent['config'];pair=cfg['production']
    require(pair['campaign_id']==row['id'] and pair['head_epoch']==row['head_epoch']
        and cfg['dataset']['digest']==q.issuer_profile(row)[0]['dataset_digest'],'ORIGINAL_CAMPAIGN_DATASET')
    require(type(cfg.get('campaign_pair'))is dict and cfg.get('perceived_plan_required')is True
        and cfg.get('endpoint_protocol')==q.endpoint_protocol(q.issuer_profile(row)[0]),'ORIGINAL_NUMERIC_SCI_PLAN_MARKER')
    return parent


def _metric(conn,row,reference):
    from . import model_lab_campaign_evidence as evidence
    metric=evidence._ref(conn,row,reference,kinds={'metric_qualification'});certificate=metric['content']
    issuer,pin=q.issuer_profile(row)
    require(certificate.get('schema_version')==q.SCHEMA and ep.qualified(certificate)
        and certificate['issuer_profile_sha256']==pin and certificate['source_sha256']==q.source_digest()
        and q.shared._timestamp(certificate['expires_at'])>now(),'CURRENT_NAMED_CERTIFICATE')
    q.approved_protocols(conn,row,issuer,evidence._authority()[0])
    return metric,issuer,pin


def _binding(row,parent,metric,issuer,material):
    from .model_lab_production_jobs import expected_variants
    from ml.ltx_lab import perceived_camera as method
    variants=tuple(expected_variants(parent['config']['production']))
    pair=parent['config']['production'];scope=pair.get('campaign_scope',{})
    shape='canonical_final_heldout'if scope.get('comparison_id')=='F01'else'canonical_baseline_only'if variants==('baseline',)else'canonical_private_pair'
    q.require_input_shapes(metric['content'],[shape])
    require(pair['settings_digest']in metric['content']['supported_settings'],'QUALIFIED_ORIGINAL_SETTINGS')
    fields={'schema_version','experiment_id','experiment_config_sha256','native_prompt','request_plans'}
    require(type(material)is dict and set(material)==fields and material['schema_version']==SCHEMA+'-original-material'
        and material['experiment_id']==parent['id'] and material['experiment_config_sha256']==parent['config_sha256']
        and material['native_prompt']==parent['config']['production']['prompt']
        and type(material['request_plans'])is dict and set(material['request_plans'])==set(variants),'ORIGINAL_REQUEST_MATERIAL')
    prompt=hashlib.sha256(material['native_prompt'].encode()).hexdigest()
    require(prompt==parent['config']['production']['prompt_digest'],'ORIGINAL_NATIVE_PROMPT')
    parameters=pair['parameters']
    require(type(parameters)is dict and type(parameters.get('duration_seconds'))is int and parameters['duration_seconds']==5
        and parameters.get('resolution')=='480p' and parameters.get('aspect_ratio')=='16:9','BOUNDED_NATIVE_TIMING_SCOPE')
    for plan in material['request_plans'].values():
        require(type(plan)is dict and set(plan)=={'schema_version','prompt_sha256','camera_plan','content_constraints'}
            and plan['schema_version']==method.SCHEMA+'-prompt-plan' and plan['prompt_sha256']==prompt
            and type(plan['camera_plan'])is list and 1<=len(plan['camera_plan'])<=32
            and type(plan['content_constraints'])is list and 1<=len(plan['content_constraints'])<=128,
            'REQUEST_SIDE_PLAN_WITHOUT_OUTPUT_DERIVED_FIELDS')
        method.validate_request_plan(plan,frames=NATIVE_GEOMETRY['frame_count'],frame_rate=NATIVE_GEOMETRY['frame_rate'])
    return {'schema_version':q.SCHEMA+'-case-plan-approval','issuer_id':issuer['issuer_id'],
        'workspace_id':row['workspace_id'],'campaign_id':row['id'],'head_epoch':row['head_epoch'],
        'dataset_digest':issuer['dataset_digest'],'method_source_digest':q.source_digest(),
        'metric_digest':metric['content_sha256'],'experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],
        'endpoint_protocol':ep.selection(metric['content']),'native_prompt_sha256':{v:prompt for v in variants},
        'planned_geometry':{v:deepcopy(NATIVE_GEOMETRY)for v in variants},
        'request_plan_sha256':{v:digest(material['request_plans'][v])for v in variants}}


def _approved(conn,row,parent,metric,issuer,authority,approval_sha,material_sha):
    from . import model_lab_campaign_evidence as evidence
    material=evidence._proof(authority,material_sha);binding=_binding(row,parent,metric,issuer,material)
    sealed=evidence._proof(authority,approval_sha);claims=q.shared._signature(sealed,issuer['issuer_public_key'])
    expected={**binding,'original_material_sha256':material_sha}
    require(set(claims)==set(expected)|{'issued_at','expires_at'} and all(claims[k]==v for k,v in expected.items())
        and parent['created_at']<=q.shared._timestamp(claims['issued_at'])<=now()<q.shared._timestamp(claims['expires_at']),
        'GENUINE_CURRENT_REQUEST_PLAN_APPROVAL')
    return binding,sealed


def record(conn,row,payload,authority):
    """Call under local operator transaction; this does not claim/start work."""
    from . import operations,crypto
    fields={'action_id','experiment_id','experiment_config_sha256','metric_reference','plan_approval_sha256','original_material_sha256'}
    require(type(payload)is dict and set(payload)==fields and q.shared.core.ID.fullmatch(str(payload['action_id'])),'REQUEST')
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
    row=q.shared.core._find(conn,row['id'],row['workspace_id']);q.shared.core.require_current(conn,row);operations.assert_writer(conn)
    q.shared._active(conn,row,row['operator_id'])
    metric,issuer,issuer_pin=_metric(conn,row,payload['metric_reference'])
    parent=_parent(conn,row,payload['experiment_id'],payload['experiment_config_sha256'],lock=True)
    require(parent['status']=='queued' and parent['attempt']==0 and not parent['cancel_requested'],'ORIGINAL_UNSTARTED_PARENT')
    for sql in ['SELECT 1 FROM model_lab_agent_calls WHERE experiment_id=%s LIMIT 1',
                'SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s LIMIT 1',
                "SELECT 1 FROM jobs WHERE payload->'model_lab_production_context'->>'experiment_id'=%s LIMIT 1"]:
        require(not conn.execute(sql,(parent['id'],)).fetchone(),'ZERO_PRIOR_AGENT_OR_NATIVE_WORK')
    binding,approval=_approved(conn,row,parent,metric,issuer,authority,payload['plan_approval_sha256'],payload['original_material_sha256'])
    intent={'schema_version':SCHEMA+'-intent','purpose':PURPOSE,'action_id':payload['action_id'],'operator_id':row['operator_id'],
        'experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],'metric_reference':payload['metric_reference'],
        'metric_digest':metric['content_sha256'],'issuer_profile_sha256':issuer_pin,'method_source_digest':q.source_digest(),
        'runtime':issuer['runtime'],'endpoint_protocol':ep.selection(metric['content']),'binding_sha256':digest(binding),
        'plan_approval_sha256':payload['plan_approval_sha256'],'original_material_sha256':payload['original_material_sha256']}
    original=conn.execute('''INSERT INTO model_lab_metric_executions
        (id,owner_key,workspace_id,campaign_id,head_epoch,operator_id,intent,intent_sha256)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *''',(uid('plan_custody'),digest({'workspace_id':row['workspace_id'],
        'campaign_id':row['id'],'head_epoch':row['head_epoch'],'purpose':PURPOSE,'experiment_id':parent['id']}),
        row['workspace_id'],row['id'],row['head_epoch'],row['operator_id'],jsonb(intent),digest(intent))).fetchone()
    value={'schema_version':SCHEMA,'purpose':PURPOSE,'execution_id':original['id'],'intent_sha256':original['intent_sha256'],
        'binding':binding,'issuer_approval':approval,'issued_at':now().isoformat()}
    receipt=crypto.seal_json(value,context=q.shared.execution_context(row))
    terminal=conn.execute('''UPDATE model_lab_metric_executions SET status='completed',receipt=%s,receipt_sha256=%s,
        finished_at=clock_timestamp() WHERE id=%s RETURNING *''',(jsonb(receipt),digest(receipt),original['id'])).fetchone()
    require(terminal and terminal['status']=='completed','COMMITTED_PROSPECTIVE_CUSTODY')
    return {'execution_id':original['id'],'receipt':receipt,'receipt_sha256':digest(receipt),
        'native_operations_started':0,'qualified':False}


def authenticate(conn,row,receipt,metric,issuer,authority,*,first_job_at=None):
    """No caller/external timestamp can replace the original server clock."""
    from . import crypto
    value=crypto.open_json(receipt,context=q.shared.execution_context(row))
    require(type(value)is dict and set(value)=={'schema_version','purpose','execution_id','intent_sha256','binding','issuer_approval','issued_at'}
        and value['schema_version']==SCHEMA and value['purpose']==PURPOSE,'PROTECTED_ORIGINAL_PLAN_RECEIPT')
    original=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (value['execution_id'],row['id'],row['workspace_id'])).fetchone()
    require(original and original['head_epoch']==row['head_epoch'] and original['status']=='completed'
        and original['receipt']==receipt and original['receipt_sha256']==digest(receipt)
        and digest(original['intent'])==original['intent_sha256']==value['intent_sha256'], 'IMMUTABLE_ORIGINAL_PLAN_CUSTODY')
    intent=original['intent'];issuer_pin=q.issuer_profile(row)[1]
    require(intent['schema_version']==SCHEMA+'-intent' and intent['purpose']==PURPOSE
        and intent['metric_digest']==metric['content_sha256'] and intent['issuer_profile_sha256']==issuer_pin
        and intent['method_source_digest']==q.source_digest() and intent['runtime']==issuer['runtime']
        and intent['endpoint_protocol']==ep.selection(metric['content']),'CURRENT_PLAN_CUSTODY_SCOPE')
    parent=_parent(conn,row,intent['experiment_id'],intent['experiment_config_sha256'])
    binding,approval=_approved(conn,row,parent,metric,issuer,authority,intent['plan_approval_sha256'],intent['original_material_sha256'])
    first=conn.execute("""SELECT min(j.created_at) AS first FROM jobs j WHERE j.id IN
        (SELECT a.job_id FROM model_lab_agent_calls a WHERE a.experiment_id=%s)
        OR j.payload->'model_lab_production_context'->>'experiment_id'=%s""",(parent['id'],parent['id'])).fetchone()
    clocks=[value for value in [first_job_at,first['first']if first else None]if value is not None]
    require(value['binding']==binding and value['issuer_approval']==approval and intent['binding_sha256']==digest(binding)
        and parent['created_at']<=original['created_at']<=q.shared._timestamp(value['issued_at'])<=original['finished_at']<=now()
        and (not clocks or original['finished_at']<min(clocks)),'ORIGINAL_SERVER_CUSTODY_BEFORE_WORK')
    q.shared._active(conn,row,issuer['issuer_id']);q.shared._active(conn,row,original['operator_id'])
    return deepcopy(binding)


def require_before_work(conn,parent):
    """Worker integration under existing workspace/parent locks; legacy unchanged."""
    from . import model_lab_campaigns as flow,model_lab_campaign_evidence as evidence
    cfg=parent['config']
    if {'engineering_qualification','engineering_comparison','engineering_critical'}&set(cfg):return
    # Scientific safety cases are policy-only; their genuine protected-case
    # approval/scan custody is the prework gate, with no numeric camera score.
    scope=cfg.get('campaign_pair')
    if not scope:return
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND workspace_id=%s',
        (scope['run_id'],parent['workspace_id'])).fetchone()
    require(run and digest(run['config'])==run['config_sha256'],'ORIGINAL_SCIENTIFIC_RUN')
    row=q.shared.core._find(conn,run['campaign_id'],parent['workspace_id'],lock=False)
    matrix=flow._matrix(conn,row)['content'];metric_hash=matrix['scientific_dependencies']['metric_qualification']
    metric=conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',
        (row['id'],metric_hash)).fetchone()
    require(metric and digest(metric['content'])==metric['content_sha256'],'CURRENT_SCIENTIFIC_METHOD')
    if metric['content'].get('schema_version')!=q.SCHEMA:return
    metric,issuer,_=_metric(conn,row,{'evidence_id':metric['id'],'digest':metric['content_sha256']})
    records=conn.execute('''SELECT * FROM model_lab_metric_executions WHERE workspace_id=%s AND campaign_id=%s AND head_epoch=%s
        AND intent->>'purpose'=%s AND intent->>'experiment_id'=%s''',(row['workspace_id'],row['id'],row['head_epoch'],PURPOSE,parent['id'])).fetchall()
    require(len(records)==1 and records[0]['status']=='completed','PRE_NATIVE_PLAN_CUSTODY_REQUIRED')
    authority,_=evidence._authority()
    first=conn.execute("SELECT min(created_at) AS first FROM jobs WHERE payload->'model_lab_production_context'->>'experiment_id'=%s",(parent['id'],)).fetchone()
    authenticate(conn,row,records[0]['receipt'],metric,issuer,authority,first_job_at=first['first']if first else None)
