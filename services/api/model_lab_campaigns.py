"""Bounded scientific campaign admission; engineering receipts never grant it.

HTTP accepts identifiers and narrower budgets. Only local typed registrars can
establish scientific evidence. Each native intent rechecks the current head,
reviews, cohort, matrix and signed execution activation before it is committed.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import os
import re

from fastapi import HTTPException
from . import model_lab as lab, model_lab_curriculum as core
from .db import audit, digest, jsonb, now, transaction, uid
from .errors import fail
from services.model_lab import curriculum
from services.model_lab.roles import manifest as role_manifest

SCHEMA = 'ltx-scientific-campaign-execution-v1'
BUDGETS = {'max_wall_seconds': (60, 7*86400), 'max_native_operations': (1, 100000),
           'max_storage_bytes': (1024**2, 2*1024**4), 'max_credits': (1, 100000)}
ACTIVE = {'queued','running','cancel_requested'}
TERMINAL = {'cancelled','completed','failed','blocked','uncertain'}
MIN_SOURCE_REVIEWERS = 3


def _event(conn, run, role, kind, detail, attempt=None):
    conn.execute('INSERT INTO model_lab_campaign_events(run_id,attempt_id,role,kind,detail)VALUES(%s,%s,%s,%s,%s)',
                 (run['id'], attempt['id'] if attempt else None, role, kind, jsonb(detail)))


def _source_reviews(conn, row):
    bound = row.get('bound_packet_entry')
    if not bound:
        return {'approve': 0, 'reject': 0, 'needs_correction': 0, 'review_ids': []}
    reviews = conn.execute("""SELECT r.id,r.decision FROM model_lab_source_reviews r
      JOIN users u ON u.id=r.reviewer_id JOIN memberships m ON m.user_id=u.id AND m.workspace_id=r.workspace_id
      WHERE r.campaign_id=%s AND r.workspace_id=%s AND r.packet_digest=%s AND r.packet_zip_sha256=%s
      AND r.reviewer_id<>%s AND r.item_count=24 AND u.deleted_at IS NULL
      AND m.role IN ('owner','admin','editor') ORDER BY r.id""",
      (row['id'],row['workspace_id'],bound['packet_digest'],bound['sha256'],row['operator_id'])).fetchall()
    result = {'approve':0,'reject':0,'needs_correction':0,'review_ids':[]}
    for review in reviews:
        result[review['decision'].replace('-','_')] += 1
        if review['decision']=='approve':result['review_ids'].append(review['id'])
    return result


def _matrix(conn, row):
    receipts = core._receipts(conn,row['id'])
    matrices = [receipt for receipt in receipts if receipt['kind']=='matrix_freeze'
                and receipt['source']=='verifier' and receipt['content'].get('status')=='verified']
    if len(matrices)!=1:
        fail(409,'model_lab_campaign_unqualified','Exactly one typed scientific matrix must be registered.')
    matrix = matrices[0]
    typed = conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='matrix_freeze' AND content_sha256=%s",
                         (row['id'],matrix['content_sha256'])).fetchone()
    if (not typed or typed['head_epoch']!=row['head_epoch'] or typed['content']!=matrix['content']
            or digest(matrix['content'])!=matrix['content_sha256']):
        fail(409,'model_lab_campaign_unqualified','The matrix needs current, typed and independently verified provenance.')
    from .model_lab_campaign_evidence import _authority
    try:current_authority_sha=_authority()[1]
    except(OSError,ValueError,KeyError,TypeError):fail(503,'model_lab_scientific_authority_unavailable','The current typed verifier authority is unavailable.')
    if typed['authority_sha256']!=current_authority_sha:fail(409,'model_lab_scientific_authority_changed','The registered matrix validator authority changed.')
    return matrix


def scientific_scope(conn, row, *, matrix=None, lock=True):
    """Actual canonical human records and immutable metadata, never flags."""
    if lock:core.require_current(conn,row)
    else:core.require_current(conn,row,lock=False)
    reviews = _source_reviews(conn,row)
    if reviews['approve']<MIN_SOURCE_REVIEWERS or reviews['reject'] or reviews['needs_correction']:
        fail(409,'model_lab_source_reviews_required','Current-packet independent human approval is required; objections must be resolved in a new revision.')
    matrix = matrix or _matrix(conn,row)
    content = matrix['content']
    cohort = conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s AND workspace_id=%s',
                          (row['id'],row['workspace_id'])).fetchone()
    if (not cohort or cohort['head_epoch']!=row['head_epoch']
            or cohort['dataset_manifest_digest']!=content.get('dataset_digest')
            or cohort['cohort_digest']!=content.get('cohort_digest')
            or not cohort['group_records']):
        fail(409,'model_lab_powered_cohort_required','A current immutable, independently powered final cohort is required.')
    dependencies = content.get('scientific_dependencies',{})
    if (type(dependencies)is not dict or set(dependencies)!={'metric_qualification','power_design','rights'}
            or any(not curriculum.SHA.fullmatch(str(value)) for value in dependencies.values())):
        fail(409,'model_lab_scientific_dependencies_required','Qualified metric, power design and rights dependencies must remain bound.')
    kinds={'metric_qualification':'metric_qualification','power_design':'power_design','rights':'distribution_rights'}
    from .model_lab_campaign_evidence import _authority
    authority,authority_sha=_authority();registered={}
    for name, checksum in dependencies.items():
        record = conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND content_sha256=%s',
                              (row['id'],checksum)).fetchone()
        if (not record or record['head_epoch']!=row['head_epoch'] or digest(record['content'])!=checksum
                or record['kind']!=kinds[name]or record['authority_sha256']!=authority_sha or record['content'].get('dataset_digest')!=content['dataset_digest']
                or name=='rights'and _timestamp(record['content']['expires_at'])<=now()):
            fail(409,'model_lab_scientific_dependency_changed','A registered scientific dependency is unavailable or changed.')
        if name=='metric_qualification':
            from .model_lab_grounded_qualification import require_input_shapes,CAMPAIGN_INPUT_SHAPES
            try:require_input_shapes(record['content'],CAMPAIGN_INPUT_SHAPES)
            except ValueError:
                fail(409,'model_lab_metric_input_shape_unsupported',
                    'This evaluator supports private pairs only. Full campaign baseline, safety and final input adapters need separate qualification.')
        registered[name]=record
    from . import model_lab_endpoint_protocol as endpoints,model_lab_campaign_evidence as evidence
    from .model_lab_campaign_results import _protocol_binding,canonical_perceived_design
    metric=registered['metric_qualification']
    settings=evidence._ref(conn,row,content['inference_settings'],kinds={'inference_settings'})
    try:
        selected=_protocol_binding(metric['content'],content,settings['content'],registered['power_design']['content'])
        if selected is not None:
            canonical_perceived_design(conn,row,metric,settings,content,registered['power_design'],authority)
    except (ValueError,KeyError,TypeError,OSError):
        fail(409,'model_lab_scientific_endpoint_protocol_changed','The current named metric, settings, statistical design and independent approvals must remain bound.')
    return {'source_review_ids':reviews['review_ids'],'packet_digest':row['bound_packet_entry']['packet_digest'],
            'cohort_digest':cohort['cohort_digest'],'groups_digest':cohort['groups_digest'],
            'matrix_receipt_sha256':matrix['content_sha256']}


def readiness(conn, request, campaign_id):
    from . import model_lab_pipeline as pipeline
    user, workspace = pipeline.readonly_scope(conn,request)
    row = core._find(conn,campaign_id,workspace['id'],lock=False)
    receipts = core._receipts(conn,row['id']); state = curriculum.derive(receipts)
    blockers = [item['id'] for item in state['prerequisites'] if item['status']!='completed']
    reviews = _source_reviews(conn,row)
    if reviews['approve']<MIN_SOURCE_REVIEWERS or reviews['reject'] or reviews['needs_correction']:blockers.append('independent_source_reviews')
    matrix = None; scope = None
    try:
        matrix = _matrix(conn,row); scope = scientific_scope(conn,row,matrix=matrix,lock=False)
    except HTTPException as error:
        blockers.append(error.detail['code'])
    comparisons = (matrix or {}).get('content',{}).get('comparisons',[])
    training = None
    if matrix and not blockers:
        try:training = pipeline.training_preview(conn,row,receipts,matrix)
        except HTTPException as error:blockers.append(error.detail['code'])
    try:
        dispatcher = dispatch_profile()
        if matrix and training:
            validate_dispatch(dispatcher,matrix['content'],training['runtime'],matrix['content']['execution_envelope']['physical_devices'][0])
        from .model_lab_production import planning_preflight
        planning_preflight(conn,workspace,'text-qwen35-9b')
    except (OSError,ValueError,KeyError,HTTPException):blockers.append('model_lab_campaign_dispatcher_unavailable')
    try:limits=budget_limits()
    except(OSError,ValueError,KeyError,TypeError):
        limits={key:list(value)for key,value in BUDGETS.items()};blockers.append('model_lab_campaign_caps_unavailable')
    snapshot = pipeline.collect(conn,row,receipts,state,reviews)
    if snapshot.invalid_records or snapshot.truncated:
        blockers.append('model_lab_pipeline_metadata_unavailable')
    final_ready={'ready':False,'blocker':blockers[0]if blockers else'model_lab_final_prerequisites_required'}
    if not blockers and matrix:
        try:
            final_ready=pipeline.final_preview(snapshot,matrix)
        except(HTTPException,ValueError,KeyError,TypeError,OSError):
            final_ready={'ready':False,'blocker':'model_lab_final_metadata_unavailable'}
    authorization = core._authorization(conn,user,workspace)
    runs = conn.execute('SELECT * FROM model_lab_campaign_runs WHERE campaign_id=%s AND workspace_id=%s ORDER BY created_at DESC LIMIT 20',
                        (campaign_id,workspace['id'])).fetchall()
    result = {'schema_version':SCHEMA,'campaign_id':campaign_id,'head_epoch':row['head_epoch'],
            'authorization':authorization,'ready':not blockers and authorization['can_setup'],
            'blockers':list(dict.fromkeys(blockers)),'source_review_counts':{key:reviews[key]for key in ('approve','reject','needs_correction')},
            'cohort':scope,'matrix_digest':(matrix or {}).get('content',{}).get('matrix_digest'),
            'comparisons':[{key:item[key]for key in ('id','techniques','recipe_digest')}for item in comparisons],
            'budget_limits':limits,'registered_budget':deepcopy((matrix or {}).get('content',{}).get('validation_budget')),
            'campaign_budget':deepcopy((matrix or {}).get('content',{}).get('campaign_budget')),
            'final_protocol':deepcopy((matrix or {}).get('content',{}).get('final_protocol')),'final_evaluation':final_ready,
            'agents':role_manifest('campaign-v1'),
            'runs':[_public(conn,run,include_events=False)for run in runs],
            'engineering':engineering(conn,row),
            'engineering_receipts_grant_admission':False,'release_qualified':False,
            'claim_scope':'canonical_metadata_preflight','admission_granted':False}
    result['pipeline']=pipeline.report(snapshot,result)
    return result


def _budget(value):
    if type(value)is not dict or set(value)!=set(BUDGETS):
        fail(422,'model_lab_campaign_budget','Use every bounded campaign budget field.')
    for key,(minimum,maximum)in budget_limits().items():
        if type(value[key])is not int or not minimum<=value[key]<=maximum:
            fail(422,'model_lab_campaign_budget','The requested campaign budget exceeds the supported bounds.')
    return deepcopy(value)


def _body(body):
    if (type(body)is not dict or set(body)!={'request_id','matrix_digest','comparison_ids','device','budget'}
            or not core.ID.fullmatch(str(body['request_id']))
            or not curriculum.SHA.fullmatch(str(body['matrix_digest']))
            or type(body['device'])is not int or body['device']not in{0,4}
            or type(body['comparison_ids'])is not list or not 1<=len(body['comparison_ids'])<=30
            or any(type(value)is not str or not core.ID.fullmatch(value)for value in body['comparison_ids'])
            or len(set(body['comparison_ids']))!=len(body['comparison_ids'])):
        fail(422,'model_lab_campaign_request','Use frozen comparison identifiers, a selected A100 and a bounded budget.')
    return {**deepcopy(body),'budget':_budget(body['budget'])}


def create(conn, request, campaign_id, body):
    user, workspace = lab.scope(conn,request,write=True)
    body = _body(body);key=request.headers.get('idempotency-key','')
    if not core.ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable bounded Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('campaign-execution:'+workspace['id'],))
    expected = digest({'campaign_id':campaign_id,'workspace_id':workspace['id'],**body})
    previous = conn.execute('SELECT * FROM model_lab_campaign_runs WHERE(operator_id=%s AND idempotency_key=%s)OR(workspace_id=%s AND request_id=%s)FOR UPDATE',
                            (user['user_id'],key,workspace['id'],body['request_id'])).fetchall()
    if previous:
        if (len(previous)!=1 or previous[0]['request_hash']!=expected or previous[0]['operator_id']!=user['user_id']
                or previous[0]['idempotency_key']!=key):fail(409,'idempotency_conflict','This identity belongs to another immutable campaign execution.')
        return _public(conn,previous[0])
    row = core._find(conn,campaign_id,workspace['id']);matrix=_matrix(conn,row)
    scope = scientific_scope(conn,row,matrix=matrix);content=matrix['content']
    if body['matrix_digest']!=content['matrix_digest']:
        fail(409,'model_lab_campaign_recipe_changed','The immutable matrix changed; refresh before dispatch.')
    available={item['id']:item for item in content['comparisons']}
    if not set(body['comparison_ids'])<=set(available):fail(422,'model_lab_comparison_unavailable','Choose only frozen comparisons.')
    ceiling=content.get('validation_budget')or content.get('campaign_budget')
    if type(ceiling)is not dict or set(ceiling)!=set(BUDGETS)or any(body['budget'][key]>ceiling[key]for key in BUDGETS):
        fail(409,'model_lab_campaign_budget','A requested budget cannot exceed the independently frozen campaign budget.')
    runtime=None
    for comparison_id in body['comparison_ids']:
        item=available[comparison_id]
        ready=core.require_training_ready(conn,campaign_id,workspace_id=workspace['id'],comparison_id=comparison_id,
            dataset_digest=content['dataset_digest'],matrix_digest=content['matrix_digest'],recipe_digest=item['recipe_digest'])
        if body['device']not in content['execution_envelope']['physical_devices']:
            fail(409,'model_lab_campaign_device','This device is outside the qualified matrix execution envelope.')
        if runtime is not None and runtime!=ready['runtime']:fail(409,'model_lab_campaign_runtime_changed','All comparisons in a run need the same qualified runtime.')
        runtime=ready['runtime']
    if conn.execute('SELECT 1 FROM model_lab_campaign_attempts WHERE campaign_id=%s AND comparison_id=ANY(%s)',
                    (campaign_id,body['comparison_ids'])).fetchone():
        fail(409,'model_lab_original_attempt_exists','Observe the original comparison; a new request cannot replay or replace it.')
    planned=sum(int(available[value].get('native_config')is not None)+len(available[value]['inference_schedule'])for value in body['comparison_ids'])
    if planned>body['budget']['max_native_operations']:fail(409,'model_lab_campaign_budget','The selected training and inference schedule exceeds this request ceiling.')
    required=work_commitments(content,body['comparison_ids'])
    if required['credits']>body['budget']['max_credits']or required['storage_bytes']>body['budget']['max_storage_bytes']:
        fail(409,'model_lab_campaign_budget','The complete selected agent/media schedule and persistent storage reservations exceed this narrower request budget.')
    prior_budgets=conn.execute("SELECT q.budget FROM model_lab_campaign_reservations q JOIN model_lab_campaign_runs r ON r.id=q.run_id WHERE q.campaign_id=%s AND coalesce(r.config->>'operation','validation')<>'final_heldout'",(campaign_id,)).fetchall()
    if any(sum(reservation['budget'][key]for reservation in prior_budgets)+body['budget'][key]>ceiling[key]for key in BUDGETS):
        fail(409,'model_lab_campaign_cumulative_budget','Earlier reservations, including uncertain attempts, consume the immutable campaign ceiling.')
    agent_capability=os.environ.get('TULSHE_MODEL_LAB_CAMPAIGN_AGENT_CAPABILITY','text-qwen35-9b')
    if agent_capability!='text-qwen35-9b':fail(503,'model_lab_campaign_agent_unavailable','A frozen local planning capability is required.')
    from .model_lab_production import planning_preflight
    planning_preflight(conn,workspace,agent_capability)
    dispatch=dispatch_profile()
    validate_dispatch(dispatch,content,runtime,body['device'])
    admitted=now();config={'schema_version':SCHEMA,'campaign_id':campaign_id,'head_epoch':row['head_epoch'],
        'dataset_digest':content['dataset_digest'],'matrix_digest':content['matrix_digest'],'device':body['device'],
        'validation_cohort':deepcopy(content.get('validation_cohort')),
        'inference_settings':deepcopy(content.get('inference_settings')),
        'serving_runtime':deepcopy(content.get('serving_runtime')),
        'serving_authority_sha256':content.get('serving_authority_sha256'),
        'full_training_input_snapshot_bytes':content.get('full_training_input_snapshot_bytes'),
        'budget':body['budget'],'execution_envelope':deepcopy(content['execution_envelope']),
        'server_caps_sha256':server_caps()[1],'pair_budget':deepcopy(content.get('pair_budget')),'native_profile_sha256':dispatch['raw_sha256'],'agent_capability_id':agent_capability,'runtime':runtime,'scientific_scope':scope,'agents':role_manifest('campaign-v1'),
        'comparisons':[deepcopy(available[value])for value in body['comparison_ids']],
        'admitted_at':admitted.isoformat(),'execution_expires_at':(admitted+timedelta(seconds=body['budget']['max_wall_seconds'])).isoformat(),
        'quality_qualified':False,'release_qualified':False}
    if 'endpoint_protocol'in content:
        config.update(endpoint_protocol=deepcopy(content['endpoint_protocol']),
            statistical_protocol_sha256=content['statistical_protocol_sha256'])
    run=conn.execute('INSERT INTO model_lab_campaign_runs(id,campaign_id,workspace_id,operator_id,session_hash,head_epoch,request_id,idempotency_key,request_hash,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
        (uid('campaign_run'),campaign_id,workspace['id'],user['user_id'],user['token_hash'],row['head_epoch'],body['request_id'],key,expected,jsonb(config),digest(config))).fetchone()
    conn.execute('INSERT INTO model_lab_campaign_reservations(run_id,campaign_id,head_epoch,matrix_digest,budget,planned_native_operations)VALUES(%s,%s,%s,%s,%s,%s)',(run['id'],campaign_id,row['head_epoch'],content['matrix_digest'],jsonb(body['budget']),planned))
    for ordinal,item in enumerate(config['comparisons']):
        conn.execute('INSERT INTO model_lab_campaign_attempts(id,run_id,campaign_id,comparison_id,ordinal,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
            (uid('campaign_attempt'),run['id'],campaign_id,item['id'],ordinal,jsonb(item),digest(item)))
    _event(conn,run,'master','admitted',{'comparisons':len(config['comparisons']),'device':body['device'],'config_sha256':run['config_sha256']})
    audit(conn,workspace['id'],user['user_id'],'model_lab.campaign_execution_created',run['id'],{'config_sha256':run['config_sha256']})
    return _public(conn,run)


def _public(conn, run, *, include_events=True):
    attempts=conn.execute('SELECT id,comparison_id,ordinal,status,native_action_id,receipt_id,error_code FROM model_lab_campaign_attempts WHERE run_id=%s ORDER BY ordinal', (run['id'],)).fetchall()
    value={key:run[key]for key in ('id','campaign_id','head_epoch','request_id','config_sha256','status','cancel_requested','error_code','created_at','started_at','finished_at')}
    value.update(schema_version=SCHEMA,operation=run['config'].get('operation','validation'),device=run['config']['device'],budget=run['config']['budget'],attempts=attempts,
        agents=run['config']['agents'],quality_qualified=False,release_qualified=False)
    if include_events:
        value['events']=conn.execute('SELECT role,kind,detail,created_at FROM model_lab_campaign_events WHERE run_id=%s ORDER BY id DESC LIMIT 100',(run['id'],)).fetchall()[::-1]
    return value


def get(conn, request, campaign_id, run_id):
    _,workspace=lab.scope(conn,request)
    row=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
                     (run_id,campaign_id,workspace['id'])).fetchone()
    if not row:fail(404,'model_lab_campaign_run_not_found','This execution is unavailable in the current workspace.')
    return _public(conn,row)


def by_request(conn, request, campaign_id, request_id):
    _,workspace=lab.scope(conn,request)
    if not core.ID.fullmatch(str(request_id)):
        fail(404,'model_lab_campaign_run_not_found','This execution request is unavailable.')
    row=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE request_id=%s AND campaign_id=%s AND workspace_id=%s',
                     (request_id,campaign_id,workspace['id'])).fetchone()
    if not row:fail(404,'model_lab_campaign_run_not_found','This execution request is unavailable in the current workspace.')
    return _public(conn,row)


def cancel(conn, request, campaign_id, run_id, body):
    user,workspace=lab.scope(conn,request,write=True)
    if body:fail(422,'model_lab_cancel_invalid','Cancellation accepts no configuration changes.')
    row=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s FOR UPDATE',
                     (run_id,campaign_id,workspace['id'])).fetchone()
    if not row:fail(404,'model_lab_campaign_run_not_found','This execution is unavailable in the current workspace.')
    if row['status']in ACTIVE:
        row=conn.execute("UPDATE model_lab_campaign_runs SET cancel_requested=true,status='cancel_requested',updated_at=now()WHERE id=%s RETURNING *",(run_id,)).fetchone()
        _event(conn,row,'master','cancel_requested',{'new_native_admissions_allowed':False})
    return _public(conn,row)



def resume(conn,request,campaign_id,run_id,body):
    """Continue untouched pending comparisons; never replay a native intent."""
    user,workspace=lab.scope(conn,request,write=True)
    if type(body)is not dict or set(body)!={'expected_config_sha256'}:
        fail(422,'model_lab_campaign_resume','Confirm the exact immutable configuration only.')
    row=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s FOR UPDATE',
        (run_id,campaign_id,workspace['id'])).fetchone()
    if not row or row['operator_id']!=user['user_id']or row['session_hash']!=user['token_hash']:
        fail(404,'model_lab_campaign_run_not_found','This original execution is unavailable.')
    if body['expected_config_sha256']!=row['config_sha256']or digest(row['config'])!=row['config_sha256']:
        fail(409,'model_lab_campaign_resume_changed','The original immutable configuration changed.')
    if row['status']in{'queued','running'}:return _public(conn,row)
    if (row['status']!='blocked'or row['error_code']not in{'CAMPAIGN_TYPED_EVALUATION_REQUIRED','CAMPAIGN_VALIDATION_SELECTION_REQUIRED'}
        or row['cancel_requested']or _timestamp(row['config']['execution_expires_at'])<=now()):
        fail(409,'model_lab_campaign_status_only','This original execution cannot be automatically resumed.')
    if conn.execute("SELECT 1 FROM model_lab_campaign_attempts WHERE run_id=%s AND status NOT IN('pending','completed')LIMIT 1",(run_id,)).fetchone():
        fail(409,'model_lab_campaign_evaluation_pending','Complete the exact typed results before continuing pending comparisons.')
    if conn.execute("SELECT 1 FROM model_lab_campaign_dispatches WHERE run_id=%s AND status<>'completed'LIMIT 1",(run_id,)).fetchone():
        fail(409,'model_lab_campaign_status_only','An original native intent remains unresolved.')
    campaign=core._find(conn,campaign_id,workspace['id'])
    if scientific_scope(conn,campaign)!=row['config']['scientific_scope']or server_caps()[1]!=row['config']['server_caps_sha256']or dispatch_profile()['raw_sha256']!=row['config']['native_profile_sha256']:
        fail(409,'model_lab_campaign_scope_changed','The original authority or bounded runtime changed.')
    # Configuration, absolute deadline, reservations, prior actions and evidence
    # are retained; only a new coordinator lease can be claimed.
    row=conn.execute("UPDATE model_lab_campaign_runs SET status='queued',worker_id=NULL,lease_token=NULL,lease_until=NULL,error_code=NULL,finished_at=NULL,updated_at=now()WHERE id=%s RETURNING *",(run_id,)).fetchone()
    _event(conn,row,'master','continue_pending_only',{'config_sha256':row['config_sha256'],'native_replay_allowed':False})
    return _public(conn,row)

def authority(conn, run,*,lock=True):
    current=conn.execute("""SELECT r.* FROM model_lab_campaign_runs r JOIN users u ON u.id=r.operator_id
      JOIN sessions s ON s.token_hash=r.session_hash AND s.user_id=u.id
      JOIN memberships m ON m.user_id=u.id AND m.workspace_id=r.workspace_id
      WHERE r.id=%s AND r.lease_token=%s AND r.lease_until>clock_timestamp()
      AND r.status='running' AND r.cancel_requested=false AND u.is_staff=true AND u.deleted_at IS NULL
      AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp() AND m.role IN ('owner','admin','editor')"""+(' FOR UPDATE OF r'if lock else''),
      (run['id'],run['lease_token'])).fetchone()
    if (not current or digest(current['config'])!=current['config_sha256']
            or _timestamp(current['config']['execution_expires_at'])<=now()):
        fail(409,'model_lab_campaign_authority_changed','The bounded delegation, lease or operator authority changed.')
    row=core._find(conn,current['campaign_id'],current['workspace_id'],lock=lock)
    scope=scientific_scope(conn,row,lock=lock)
    if server_caps()[1]!=current['config']['server_caps_sha256']:fail(409,'model_lab_campaign_caps_changed','The operator server caps changed; the original budget was not increased.')
    if dispatch_profile()['raw_sha256']!=current['config']['native_profile_sha256']:fail(409,'model_lab_campaign_dispatcher_changed','The exact bounded native dispatcher profile changed.')
    if row['head_epoch']!=current['head_epoch']or scope!=current['config']['scientific_scope']or role_manifest('campaign-v1')!=current['config']['agents']:
        fail(409,'model_lab_campaign_scope_changed','The current campaign, reviews, cohort or versioned agent skills changed.')
    return current


def claim(worker_id, lease_seconds=120):
    if not core.ID.fullmatch(str(worker_id))or type(lease_seconds)is not int or not 30<=lease_seconds<=300:
        raise ValueError('CAMPAIGN_WORKER_LEASE')
    with transaction()as conn:
        # Losing a coordinator lease never grants a second native submission.
        stale=conn.execute("SELECT * FROM model_lab_campaign_runs WHERE status IN ('running','cancel_requested')AND lease_until<clock_timestamp()FOR UPDATE SKIP LOCKED").fetchall()
        for row in stale:
            conn.execute("UPDATE model_lab_campaign_runs SET status='uncertain',error_code='CAMPAIGN_COORDINATOR_LEASE_EXPIRED',finished_at=now()WHERE id=%s",(row['id'],))
            _event(conn,row,'master','status_only_recovery',{'automatic_resubmission':False})
        row=conn.execute("SELECT * FROM model_lab_campaign_runs WHERE status='queued'ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1").fetchone()
        if not row:return None
        row=conn.execute("UPDATE model_lab_campaign_runs SET status='running',worker_id=%s,lease_token=%s,lease_until=clock_timestamp()+%s*interval '1 second',started_at=now(),updated_at=now()WHERE id=%s RETURNING *",
                         (worker_id,uid('campaign_lease'),lease_seconds,row['id'])).fetchone()
        try:authority(conn,row)
        except HTTPException as error:
            conn.execute("UPDATE model_lab_campaign_runs SET status='blocked',error_code=%s,finished_at=now()WHERE id=%s",(error.detail['code'],row['id']))
            return None
        return row


def _timestamp(value):
    parsed=datetime.fromisoformat(value)
    if parsed.tzinfo is None:raise ValueError('CAMPAIGN_TIMEZONE_REQUIRED')
    return parsed


def validate_agent_quote(conn,workspace,user,context,body,cap):
    from services.model_lab.roles import ROLE_IDS
    fields={'run_id','attempt_id','slot','role','round','config_sha256'}
    if (type(context)is not dict or set(context)!=fields or context['role']not in ROLE_IDS
            or type(context['round'])is not int or not 0<=context['round']<=2
            or any(type(context[key])is not str or not core.ID.fullmatch(context[key])for key in('run_id','attempt_id','slot'))
            or not curriculum.SHA.fullmatch(str(context['config_sha256']))):raise ValueError('CAMPAIGN_AGENT_CONTEXT')
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(context['run_id'],)).fetchone()
    if not run or run['workspace_id']!=workspace['id']or run['operator_id']!=user['user_id']or run['config_sha256']!=context['config_sha256']:
        raise ValueError('CAMPAIGN_AGENT_SCOPE')
    authority(conn,run)
    intent=conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s',(run['id'],context['slot'])).fetchone()
    if (not intent or intent['attempt_id']!=context['attempt_id']or intent['role']!=context['role']
            or intent['round']!=context['round']or intent['request_sha256']!=digest(body)
            or cap['id']!=run['config']['agent_capability_id']or cap['mode']!='text'
            or cap['route']not in{'native-vllm-text','native-dedicated-text','native-sglang-text-64k-bf16'}
            or type(body.get('parameters',{}).get('max_output_tokens'))is not int
            or not 1<=body['parameters']['max_output_tokens']<=512):raise ValueError('CAMPAIGN_AGENT_ORIGINAL_INTENT')
    return run


def child_live(conn,job_id,payload):
    """Read-only cancellation/publication fence; never takes parent locks."""
    if type(payload)is not dict or payload.get('internal_purpose')!='model_lab_campaign':return False
    context=payload.get('model_lab_campaign_context')
    if type(context)is not dict or set(context)!={'run_id','attempt_id','slot','role','round','config_sha256'}:return False
    item=conn.execute("""SELECT c.*,r.config,r.config_sha256,r.workspace_id,r.operator_id,r.head_epoch,
      r.campaign_id,r.status,r.cancel_requested,r.lease_until,j.payload,j.workspace_id AS child_workspace,
      j.user_id AS child_operator,j.max_credits,u.is_staff,u.deleted_at,s.revoked_at,s.expires_at,m.role AS member_role,
      h.campaign_id AS current_campaign_id,h.epoch AS current_head_epoch
      FROM model_lab_campaign_agent_calls c JOIN model_lab_campaign_runs r ON r.id=c.run_id
      JOIN jobs j ON j.id=c.job_id JOIN users u ON u.id=r.operator_id
      JOIN sessions s ON s.token_hash=r.session_hash AND s.user_id=u.id
      JOIN memberships m ON m.workspace_id=r.workspace_id AND m.user_id=u.id
      JOIN model_lab_campaigns campaign ON campaign.id=r.campaign_id
      JOIN model_lab_curriculum_heads h ON h.workspace_id=r.workspace_id AND h.dataset_id=campaign.dataset_id
      WHERE c.job_id=%s AND c.run_id=%s AND c.slot=%s""",(job_id,context.get('run_id'),context.get('slot'))).fetchone()
    if not item:return False
    expected={'run_id':item['run_id'],'attempt_id':item['attempt_id'],'slot':item['slot'],'role':item['role'],
              'round':item['round'],'config_sha256':item['config_sha256']}
    try:
        return bool(context==expected and item['payload']==payload and item['child_workspace']==item['workspace_id']
            and item['child_operator']==item['operator_id']and item['max_credits']==item['credits']
            and item['status']=='running'and not item['cancel_requested']and item['lease_until']>now()
            and item['is_staff']and item['deleted_at']is None and item['revoked_at']is None and item['expires_at']>now()
            and item['member_role']in{'owner','admin','editor'}and item['current_campaign_id']==item['campaign_id']
            and item['current_head_epoch']==item['head_epoch']and digest(item['config'])==item['config_sha256']
            and _timestamp(item['config']['execution_expires_at'])>now()
            and item['config']['agents']==role_manifest('campaign-v1')
            and payload['capability_id']==item['config']['agent_capability_id']and payload['mode']=='text'
            and type(payload.get('parameters',{}).get('max_output_tokens'))is int and 1<=payload['parameters']['max_output_tokens']<=512)
    except(ValueError,TypeError,KeyError):return False


def heartbeat(run,lease_seconds=120):
    with transaction()as conn:
        authority(conn,run)
        return bool(conn.execute('UPDATE model_lab_campaign_runs SET lease_until=clock_timestamp()+%s*interval \'1 second\',updated_at=now()WHERE id=%s AND lease_token=%s RETURNING id',
                 (lease_seconds,run['id'],run['lease_token'])).fetchone())


def reserve_native(run,attempt):
    """Commit once before host effects; even failed/uncertain actions are burned."""
    with transaction()as conn:
        current=authority(conn,run)
        value=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND run_id=%s FOR UPDATE',(attempt['id'],run['id'])).fetchone()
        if not value or value['status']!='pending'or value['native_action_id']is not None:
            fail(409,'model_lab_original_attempt_exists','Only original status recovery is allowed after dispatch intent.')
        value=effective_attempt(conn,run,value)
        row=core._find(conn,current['campaign_id'],current['workspace_id'])
        native=value['config'].get('native_config')
        if native is None:raise ValueError('CAMPAIGN_NO_TRAINING_OPERATION')
        ready=core.require_training_ready(conn,row['id'],workspace_id=row['workspace_id'],comparison_id=value['comparison_id'],
            dataset_digest=current['config']['dataset_digest'],matrix_digest=current['config']['matrix_digest'],recipe_digest=value['config']['recipe_digest'])
        if ready['runtime']!=current['config']['runtime']:raise ValueError('CAMPAIGN_RUNTIME_CHANGED')
        count=conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches WHERE run_id=%s',(run['id'],)).fetchone()['n']
        from .model_lab_production_jobs import expected_variants
        pair_rows=conn.execute('SELECT pair FROM model_lab_campaign_pairs WHERE run_id=%s',(run['id'],)).fetchall()
        count+=sum(len(expected_variants(value['pair']))for value in pair_rows)
        if (campaign_remaining:=(_timestamp(current['config']['execution_expires_at'])-now()).total_seconds())<native['max_wall_seconds']+180:
            raise ValueError('CAMPAIGN_ORIGINAL_WALL_BUDGET_EXHAUSTED')
        if count>=current['config']['budget']['max_native_operations']:raise ValueError('CAMPAIGN_NATIVE_BUDGET_EXHAUSTED')
        reserve_storage(conn,run,'native:'+value['id'],native['max_output_bytes']+run['config']['full_training_input_snapshot_bytes']+2*1024**2,
            {'kind':'native-output-and-complete-snapshot','config_sha256':value['config_sha256'],'snapshot_bytes':run['config']['full_training_input_snapshot_bytes'],'output_cap':native['max_output_bytes']})
        action=uid('campaign_native');intent={'schema_version':SCHEMA+'-dispatch','run_id':run['id'],'attempt_id':value['id'],
            'native_action_id':action,'campaign_id':run['campaign_id'],'head_epoch':run['head_epoch'],
            'run_config_sha256':run['config_sha256'],'attempt_config_sha256':value['config_sha256'],
            'device':run['config']['device'],'runtime':run['config']['runtime']}
        conn.execute('INSERT INTO model_lab_campaign_dispatches(action_id,run_id,attempt_id,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s)',
            (action,run['id'],value['id'],jsonb(intent),digest(intent)))
        updated=conn.execute("UPDATE model_lab_campaign_attempts SET native_action_id=%s,status='preparing',started_at=now(),updated_at=now()WHERE id=%s RETURNING *",(action,value['id'])).fetchone()
        updated=effective_attempt(conn,run,updated)
        _event(conn,run,'master','native_intent_committed',{'native_action_id':action,'automatic_replay_allowed':False},updated)
        return updated


def record_native_result(run,attempt,result):
    from services.model_lab import campaign_native
    checked=campaign_native.verify_host_receipt(result,run,attempt)
    with transaction()as conn:
        authority(conn,run)
        dispatch=conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s FOR UPDATE',(attempt['native_action_id'],)).fetchone()
        if not dispatch or dispatch['attempt_id']!=attempt['id']or dispatch['status']!='reserved':raise ValueError('CAMPAIGN_ORIGINAL_DISPATCH_CHANGED')
        conn.execute("UPDATE model_lab_campaign_dispatches SET status='completed',receipt=%s,receipt_sha256=%s,updated_at=now()WHERE action_id=%s",
            (jsonb(result),digest(result),attempt['native_action_id']))
        conn.execute("UPDATE model_lab_campaign_attempts SET status='awaiting_evaluation',updated_at=now()WHERE id=%s",(attempt['id'],))
        _event(conn,run,'training_verifier','native_completed',{'native_action_id':attempt['native_action_id'],'receipt_sha256':digest(checked)},attempt)
        return checked


def finish(run,status,*,error_code=None):
    if status not in TERMINAL:raise ValueError('CAMPAIGN_FINAL_STATE')
    with transaction()as conn:
        current=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND lease_token=%s FOR UPDATE',(run['id'],run['lease_token'])).fetchone()
        if not current or current['status']in TERMINAL:return False
        unresolved=conn.execute("SELECT 1 FROM model_lab_campaign_dispatches WHERE run_id=%s AND status IN('reserved','running','uncertain')LIMIT 1",(run['id'],)).fetchone()
        if unresolved:status='uncertain'
        if status=='completed'and conn.execute("SELECT 1 FROM model_lab_campaign_attempts WHERE run_id=%s AND status<>'completed'LIMIT 1",(run['id'],)).fetchone():
            raise ValueError('CAMPAIGN_EVALUATION_STILL_PENDING')
        conn.execute("UPDATE model_lab_campaign_runs SET status=%s,error_code=%s,finished_at=now(),updated_at=now(),lease_until=NULL WHERE id=%s",(status,error_code,run['id']))
        conn.execute("UPDATE jobs SET cancel_requested=true WHERE id IN(SELECT job_id FROM model_lab_campaign_agent_calls WHERE run_id=%s)AND state NOT IN('completed','partial','failed','cancelled')",(run['id'],))
        _event(conn,run,'master','finished',{'status':status,'error_code':error_code,'quality_qualified':False})
        return True


def effective_attempt(conn,run,attempt):
    from services.model_lab import campaign_matrix
    if attempt.get('execution_config')is not None:
        if digest(attempt['execution_config'])!=attempt['execution_config_sha256']:raise ValueError('CAMPAIGN_REPEAT_BINDING_CHANGED')
        return {**attempt,'config':attempt['execution_config'],'config_sha256':attempt['execution_config_sha256']}
    policy=attempt['config'].get('native_config')
    if not campaign_matrix.deferred(policy):return attempt
    authority(conn,run)
    records=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='technique_result'AND head_epoch=%s",(run['campaign_id'],run['head_epoch'])).fetchall()
    by_trial={value['content'].get('comparison_id'):value for value in records if value['content'].get('comparison_id')in policy['alternatives']}
    if set(by_trial)!=set(policy['alternatives']):raise ValueError('CAMPAIGN_VALIDATION_SELECTION_REQUIRED')
    for trial,record in by_trial.items():
        content=record['content'];require_valid=(digest(content)==record['content_sha256']
            and content.get('matrix_digest')==run['config']['matrix_digest']and content.get('dataset_digest')==run['config']['dataset_digest']
            and content.get('selection_split')=='validation'and content.get('outcome')in{'positive','negative'}
            and type(content.get('primary_gain'))in{int,float}and math.isfinite(content['primary_gain']))
        if not require_valid:raise ValueError('CAMPAIGN_VALIDATION_SELECTION_UNVERIFIED')
    schedules={value['content'].get('validation_schedule_digest')for value in by_trial.values()}
    if len(schedules)!=1 or None in schedules:raise ValueError('CAMPAIGN_VALIDATION_SELECTION_UNMATCHED')
    winner=min(by_trial,key=lambda trial:(-by_trial[trial]['content']['primary_gain'],trial))
    config={**deepcopy(attempt['config']),'native_config':deepcopy(policy['alternatives'][winner]),
        'recipe_digest':policy['alternatives'][winner]['recipe_digest'],'matrix_policy_digest':attempt['config']['recipe_digest'],
        'selected_from_validation':{'trial_id':winner,'selection_rule':campaign_matrix.SELECTION_RULE,
            'evidence_ids':sorted(value['id']for value in by_trial.values()),
            'evidence_digest':digest({trial:value['content_sha256']for trial,value in by_trial.items()})}}
    conn.execute('UPDATE model_lab_campaign_attempts SET execution_config=%s,execution_config_sha256=%s WHERE id=%s AND execution_config IS NULL',
                 (jsonb(config),digest(config),attempt['id']))
    _event(conn,run,'master','validation_repeat_bound',{'comparison_id':attempt['comparison_id'],'selected_trial':winner,'config_sha256':digest(config)},attempt)
    return {**attempt,'execution_config':config,'execution_config_sha256':digest(config),'config':config,'config_sha256':digest(config)}


def dispatch_profile():
    if os.environ.get('TULSHE_MODEL_LAB_CAMPAIGN_ENABLED')!='1':
        fail(503,'model_lab_campaign_dispatcher_unavailable','The bounded campaign dispatcher is not enabled by its operator.')
    from services.model_lab import campaign_native
    path=os.environ.get(campaign_native.CONFIG_ENV)
    if not path:fail(503,'model_lab_campaign_dispatcher_unavailable','The signed native dispatcher profile is unavailable.')
    return campaign_native.load_profile(path)


def engineering(conn,row):
    from .model_lab_engineering import summary
    return summary(conn,row)


def validate_dispatch(dispatch,matrix,runtime,device):
    from services.model_lab.campaign_matrix import deferred,pipeline_cap
    profile=dispatch['value'];image=dispatch['image']
    expected={'runtime_image_digest':image['image_digest'],'executor_digest':profile['executor_digest'],'engine_digest':profile['engine_digest']}
    if (profile['device']!=device or any(runtime.get(key)!=value for key,value in expected.items())
        or type(matrix.get('full_training_input_snapshot_bytes'))is not int
        or not 0<matrix['full_training_input_snapshot_bytes']<=profile['max_snapshot_bytes']):
        fail(409,'model_lab_campaign_dispatcher_mismatch','The frozen runtime, physical A100 or complete input snapshot exceeds this operator dispatcher profile.')
    if 'max_pipeline_wall_seconds'in profile and profile['max_pipeline_wall_seconds']!=pipeline_cap(matrix['execution_envelope']):
        fail(409,'model_lab_campaign_dispatcher_mismatch','The explicit whole-host pipeline cap differs from the frozen execution envelope.')
    for comparison in matrix['comparisons']:
        native=comparison.get('native_config')
        configs=list(native['alternatives'].values())if deferred(native)else[native]if native is not None else[]
        for config in configs:
            if (config.get('physical_device')!=device
                or any(type(config.get(field))is not int or config[field]>profile[cap]for field,cap in
                    [('steps','max_steps'),('max_wall_seconds','max_wall_seconds'),('max_output_bytes','max_output_bytes')])):
                fail(409,'model_lab_campaign_dispatcher_mismatch','A frozen recipe or validation-repeat alternative exceeds the qualified native dispatcher caps.')
    return True


def credit_commitments(conn,run):
    agents=conn.execute('SELECT coalesce(sum(credits),0)n FROM model_lab_campaign_agent_calls WHERE run_id=%s',(run['id'],)).fetchone()['n']
    pairs=conn.execute("SELECT coalesce(sum((e.config->'parameters'->>'max_credits')::numeric),0)n FROM model_lab_campaign_pairs p JOIN model_lab_experiments e ON e.id=p.experiment_id WHERE p.run_id=%s",(run['id'],)).fetchone()['n']
    batches=conn.execute('SELECT config,config_sha256 FROM model_lab_campaign_safety_batches WHERE run_id=%s',(run['id'],)).fetchall()
    for batch in batches:
        if digest(batch['config'])!=batch['config_sha256']:raise ValueError('CAMPAIGN_SAFETY_BUDGET_CHANGED')
    return agents+pairs+sum(len(batch['config']['inputs']['cases'])*batch['config']['per_case_credit_reservation']for batch in batches)


def reserve_storage(conn,run,scope,amount,detail):
    """Durable conservative commitments; failure/uncertainty never frees bytes."""
    authority(conn,run)
    if type(amount)is not int or amount<=0 or type(scope)is not str or not 1<=len(scope)<=160:
        raise ValueError('CAMPAIGN_STORAGE_RESERVATION')
    previous=conn.execute('SELECT * FROM model_lab_campaign_storage_reservations WHERE run_id=%s AND scope=%s',
                          (run['id'],scope)).fetchone()
    if previous:
        if previous['bytes']!=amount or previous['detail_sha256']!=digest(detail)or digest(previous['detail'])!=digest(detail):
            raise ValueError('CAMPAIGN_STORAGE_ORIGINAL_SCOPE_CHANGED')
        return previous
    used=conn.execute('SELECT coalesce(sum(bytes),0)n FROM model_lab_campaign_storage_reservations WHERE run_id=%s',(run['id'],)).fetchone()['n']
    if used+amount>run['config']['budget']['max_storage_bytes']:
        raise ValueError('CAMPAIGN_CUMULATIVE_STORAGE_BUDGET_EXHAUSTED')
    return conn.execute('INSERT INTO model_lab_campaign_storage_reservations(id,run_id,scope,bytes,detail,detail_sha256)VALUES(%s,%s,%s,%s,%s,%s)RETURNING *',
        (uid('campaign_storage'),run['id'],scope,amount,jsonb(detail),digest(detail))).fetchone()


HARD_CAPS={'max_wall_seconds':90*86400,'max_native_operations':1000000,'max_storage_bytes':64*1024**4,'max_credits':100000000}

def server_caps():
    path=os.environ.get('TULSHE_MODEL_LAB_CAMPAIGN_CAPS_FILE')
    defaults={key:bounds[1]for key,bounds in BUDGETS.items()}
    if not path:return defaults,digest({'schema_version':'ltx-campaign-server-caps-v1','limits':defaults})
    value,checksum=core._private_record(path)
    if(type(value)is not dict or set(value)!={'schema_version','limits'}or value['schema_version']!='ltx-campaign-server-caps-v1'
        or type(value['limits'])is not dict or set(value['limits'])!=set(BUDGETS)
        or any(type(value['limits'][key])is not int or not BUDGETS[key][0]<=value['limits'][key]<=HARD_CAPS[key]for key in BUDGETS)):
        raise ValueError('CAMPAIGN_SERVER_CAPS')
    return deepcopy(value['limits']),checksum

def budget_limits():
    caps,_=server_caps()
    return {key:[bounds[0],caps[key]]for key,bounds in BUDGETS.items()}


def work_commitments(matrix,comparison_ids):
    from services.workers.media.native.story_video_spec import PRICE_CREDITS
    from services.model_lab.campaign_matrix import deferred
    selected=[value for value in matrix['comparisons']if value['id']in comparison_ids]
    parents=sum(len({(case['sample_id'],case['seed'])for case in item['inference_schedule']})for item in selected)
    media=sum(len(item['inference_schedule'])for item in selected)
    credits=16*20*len(selected)+9*20*parents+PRICE_CREDITS*media
    storage=parents*(4*matrix['pair_budget']['max_storage_bytes']+2*1024**2)
    for item in selected:
        native=item.get('native_config')
        if native is None:continue
        config=next(iter(native['alternatives'].values()))if deferred(native)else native
        storage+=config['max_output_bytes']+matrix['full_training_input_snapshot_bytes']+2*1024**2
        storage+=512*1024**2+4*1024**2+1024**2 # one bounded approved adapter copy
    storage+=matrix.get('reference_storage_reservation_bytes',0)
    return {'credits':credits,'storage_bytes':storage,'native_operations':sum(item.get('native_config')is not None for item in selected)+media}
