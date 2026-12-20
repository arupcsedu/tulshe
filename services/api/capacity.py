"""Durable operational admission and resource-weighted workspace scheduling.

GPU estimates bound queued work. They are planning ceilings, never measured usage
or a billing source. Actual execution occupancy is counted from fenced DB leases.
"""
from decimal import Decimal
import os
import stat
from . import config
from .errors import fail
from services.workers.gpu_policy import GPUProfileError,physical_device,require_device

LOCK_ID=7092123
MAX_ADMITTED_JOBS=1000
WEIGHTS={'free':1,'creator':2,'pro':4,'team':10,'enterprise':10}
TERMINAL_SQL="('completed','partial','failed','cancelled')"

def queue_for(q):
    if q['mode']=='export':return 'encoding'
    if q['route'] in {'native-sglang-text','native-sglang-text-64k-bf16'}:return 'research'
    if 'research' in q['mode']:return 'research'
    if q['route'].startswith(('fixture-provider','live-provider-')):return 'provider'
    if q['mode']=='text':return 'interactive'
    if q['mode']=='image':return 'image'
    return 'long-media' if q['mode'] in {'song','video'} else 'short-media'

def requirements(q):
    """Reserve the full allowed context, not a byte/token approximation."""
    try:device=physical_device(q)
    except GPUProfileError:fail(503,'capacity_unavailable','This model has no approved physical GPU placement.')
    route=q['route'];mode=q['mode'];limits=q['limits'];params=q.get('parameters',{})
    if route=='native-conditioned-video'and q.get('conditioning',{}).get('target')=='ltx25-audio'and device!=4:
        fail(503,'capacity_unavailable','The accepted LTX profile is admitted only on physical GPU4.')
    private_story_zero=(route=='native-story-video'and q.get('internal_purpose')=='model_lab_production'
                        and device==0 and q.get('resource_pool_id')=='gpu-image')
    if route=='native-story-video'and not private_story_zero and(device!=4 or q.get('resource_pool_id')!='gpu-media'):
        fail(503,'capacity_unavailable','The accepted public video profile requires physical GPU4 and the media pool.')
    tokens=0;gpu=0
    if route in {'trained-smollm-cpu','trained-private-smollm-cpu'}:pool='cpu-trained'
    elif route in {'native-vllm-text','native-dedicated-text'}:pool='gpu-text'
    elif route=='native-sglang-text-64k-bf16':pool='gpu-research64k'
    elif route in {'wikipedia-qwen38-research','approved-web-qwen38-research','original-corpus-qwen38-reasoning','native-sglang-text'}:pool='gpu-research'
    elif route in {'native-diffusers-image','native-diffusers-pair-image'}:pool='gpu-image'
    elif route=='native-private-adapter':
        pool=q.get('resource_pool_id')
        if pool not in {'gpu-text','gpu-image','gpu-media'}:fail(503,'capacity_unavailable','This private model has no admitted GPU pool.')
    elif route=='native-story-video':pool='gpu-image'if private_story_zero else'gpu-media'
    elif route=='native-conditioned-video':
        pool=q.get('resource_pool_id','gpu-media')
        if pool not in {'gpu-media','gpu-image'}:fail(503,'capacity_unavailable','This conditioned worker has no approved physical device pool.')
    elif route in {'native-maya-tts','native-qwen3-tts','native-acestep-music','native-acestep-music-120','native-kandinsky-video-720','native-kandinsky-video-hd','native-kandinsky6-video','native-moss-effects'}:pool='gpu-media'
    elif mode=='export':pool='cpu-encoding'
    elif route.startswith('live-provider-text-'):pool='external-text'
    elif route.startswith(('fixture-provider','live-provider-')):pool='external-provider'
    elif mode=='text':pool='cpu-interactive'
    elif 'research' in mode:pool='cpu-research'
    else:pool='cpu-media'
    if mode=='text':
        tokens=limits.get('max_input_tokens',8000)+params.get('max_output_tokens',limits.get('max_output_tokens',2000))
    elif 'research' in mode and route not in {'approved-web-readonly','workspace-documents-readonly'}:
        tokens=limits.get('max_model_input_tokens',16000)+limits.get('max_model_output_tokens',limits.get('max_output_tokens',6000))
    if route=='native-sglang-text-64k-bf16':
        tokens+=2
    if pool=='gpu-research64k':gpu=600000
    elif pool=='gpu-text':gpu=180000
    elif pool=='gpu-research':gpu=180000 if route=='native-sglang-text' else 600000 # text or two research stages
    elif pool=='gpu-image':
        if route=='native-story-video':
            from .story_video import accepted_execution_seconds
            gpu=accepted_execution_seconds(q)*1000
        elif route=='native-diffusers-pair-image':
            if type(limits.get('max_execution_seconds'))is not int or limits['max_execution_seconds']!=180:
                fail(503,'capacity_unavailable','The exact pair-image execution budget changed.')
            gpu=180000
        elif route=='native-conditioned-video' and q.get('conditioning',{}).get('target')in {'wan22-performer','ltx25-audio'}:
            from .conditioning import accepted_execution_seconds
            gpu=accepted_execution_seconds(q)*1000
        else:gpu=600000 if route=='native-conditioned-video' else 120000
    elif pool=='gpu-media':
        # Separate from the real output duration/frames and authoritative usage.
        if route=='native-story-video':
            from .story_video import accepted_execution_seconds
            gpu=accepted_execution_seconds(q)*1000
        elif route=='native-kandinsky-video-hd':
            from services.workers.media.native.video_hd import profile
            expected=profile(q['capability_id'])['execution_seconds']
            if type(limits.get('max_execution_seconds'))is not int or limits['max_execution_seconds']!=expected:
                fail(503,'capacity_unavailable','The accepted native HD execution budget changed.')
            gpu=expected*1000
        else:gpu=600000 if route=='native-private-adapter' else {'native-maya-tts':900000,'native-qwen3-tts':180000,'native-acestep-music':600000,'native-acestep-music-120':600000,'native-kandinsky-video-720':900000,'native-kandinsky6-video':300000,'native-conditioned-video':300000,'native-moss-effects':180000}[route]
    if q.get('environment_profile')=='gpu-staging' and not pool.startswith('gpu-'):
        fail(503,'capacity_unavailable','This model has no deployed GPU capacity policy.')
    units=gpu if gpu else tokens if tokens else max(1,params.get('duration_seconds',1))*1000
    if route=='approved-web-readonly':
        # This extractive route performs bounded network/capture work, not LLM
        # inference. It must not reserve fictitious model-context tokens.
        units=(params.get('max_searches',limits['max_searches'])+params.get('max_pages',limits['max_pages']))*1000
    if route=='workspace-documents-readonly':
        # Bound local file and excerpt work; this route never invokes a model.
        units=limits['max_input_bytes']+limits['max_passages']*limits['max_passage_chars']*4
    if route.startswith('live-provider-'):units=limits['max_provider_units_ms']
    return {'pool_id':pool,'task_queue':queue_for(q),'capability_id':q['capability_id'],'context_tokens':tokens,'estimated_gpu_millis':gpu,'work_units':units}

def lock(conn):
    # Cross-workspace and cross-lane capacity checks must serialize. Workspace
    # locks are always acquired first, matching admission/claim/settlement order.
    conn.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK_ID,))

def overload(pool,constraint):
    fail(429,'overloaded','This model queue is at its capacity. Retry shortly.',pool_id=pool,constraint=constraint,retry_after_seconds=2)

def maintenance_path(device):
    """Owner-controlled marker shared with the cold-profile deployment manager."""
    return config.DATA_ROOT/'two-a100'/'maintenance'/(str(require_device(device))+'.json')

def in_maintenance(device):
    path=maintenance_path(device)
    try:path.lstat()
    except FileNotFoundError:return False
    except OSError:return True # An unreadable control directory cannot grant GPU admission.
    return True

def device_unavailable(device):
    """A physical fault fences every colocated runtime, including legacy names."""
    if in_maintenance(device):return True
    directory=config.DATA_ROOT/'two-a100'/'devices'/str(require_device(device))
    try:
        if not stat.S_ISDIR(directory.lstat().st_mode):return True
        with os.scandir(directory) as entries:
            return any(entry.name.endswith('.poison') for entry in entries)
    except FileNotFoundError:return False
    except OSError:return True

def training_busy(conn,device):
    if device is None:return False
    if conn.execute("SELECT 1 FROM native_training_actions WHERE device=%s AND execution_state IN ('preparing','running','uncertain') LIMIT 1",(device,)).fetchone():return True
    lab=conn.execute("SELECT to_regclass('model_lab_native_actions') AS name").fetchone()
    if lab and lab['name']and conn.execute("SELECT 1 FROM model_lab_native_actions WHERE device=%s AND execution_state IN ('preparing','running','restoring','uncertain') LIMIT 1",(device,)).fetchone():return True
    campaign=conn.execute("SELECT to_regclass('model_lab_campaign_dispatches') AS name").fetchone()
    return bool(campaign and campaign['name']and conn.execute("SELECT 1 FROM model_lab_campaign_dispatches d JOIN model_lab_campaign_runs r ON r.id=d.run_id WHERE (r.config->>'device')::integer=%s AND d.status IN('reserved','running','uncertain')LIMIT 1",(device,)).fetchone())

def check(conn,q):
    lock(conn)
    req=requirements(q)
    device=physical_device(q)
    if device is not None and (device_unavailable(device) or training_busy(conn,device)):
        fail(503,'capacity_unavailable','This model is temporarily unavailable during maintenance or recovery. No credits were reserved.')
    policy=conn.execute('SELECT * FROM resource_pools WHERE id=%s',(req['pool_id'],)).fetchone()
    if not policy:fail(503,'capacity_unavailable','This model has no deployed capacity policy.')
    # Include legacy jobs created before the migration or by a previous app
    # version, so missing new metadata cannot bypass this admission check.
    rows=live_reservations(conn)
    if len(rows)>=MAX_ADMITTED_JOBS:overload(req['pool_id'],'global_jobs')
    rows=[row for row in rows if row['pool_id']==req['pool_id']]
    checks=[
        ('pool_jobs',len(rows)+1,policy['max_admitted_jobs']),
        ('capability_jobs',sum(row['capability_id']==req['capability_id'] for row in rows)+1,policy['max_capability_jobs']),
        ('context_tokens',sum(row['context_tokens'] for row in rows)+req['context_tokens'],policy['max_admitted_tokens']),
        ('estimated_gpu_millis',sum(row['estimated_gpu_millis'] for row in rows)+req['estimated_gpu_millis'],policy['max_admitted_gpu_millis']),
        ('single_context_tokens',req['context_tokens'],policy['max_running_tokens']),
    ]
    for name,value,maximum in checks:
        if value>maximum:overload(req['pool_id'],name)
    return req,policy

def live_reservations(conn):
    # This bounded local control plane caps total live work at1000. Terminal
    # rows cannot consume capacity even during an older-writer rollback.
    # Existing reservations need placement only. Do not materialize private
    # prompts/source pins across every workspace just to arbitrate GPU lanes.
    # Pre-migration rows still need the full envelope for one bounded backfill.
    rows=conn.execute(f"SELECT j.id,j.workspace_id,CASE WHEN c.job_id IS NULL THEN j.payload ELSE jsonb_build_object('route',j.payload->'route','environment_profile',j.payload->'environment_profile','resource_pool_id',j.payload->'resource_pool_id','internal_purpose',j.payload->'internal_purpose','model_lab_production_context',j.payload->'model_lab_production_context') END payload,w.plan,o.created_at,o.task_queue,o.virtual_finish,o.lease_until,o.done,c.pool_id,c.capability_id,c.context_tokens,c.estimated_gpu_millis,c.work_units,c.released_at FROM jobs j JOIN workspaces w ON w.id=j.workspace_id JOIN outbox o ON o.job_id=j.id LEFT JOIN job_capacity c ON c.job_id=j.id WHERE j.state NOT IN {TERMINAL_SQL}").fetchall()
    for row in rows:
        if row['pool_id'] is None:row.update(requirements(row['payload']))
    return rows

def reserve(conn,job_id,workspace,req,policy):
    conn.execute('INSERT INTO job_capacity(job_id,pool_id,capability_id,task_queue,context_tokens,estimated_gpu_millis,work_units,policy_version) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(job_id,req['pool_id'],req['capability_id'],req['task_queue'],req['context_tokens'],req['estimated_gpu_millis'],req['work_units'],policy['policy_version']))
    scheduler_key='pool:'+req['pool_id']
    previous=conn.execute('INSERT INTO workspace_scheduler(workspace_id,task_queue) VALUES(%s,%s) ON CONFLICT(workspace_id,task_queue) DO UPDATE SET workspace_id=excluded.workspace_id RETURNING virtual_finish',(workspace['id'],scheduler_key)).fetchone()['virtual_finish']
    finish=max(previous,policy['virtual_time'])+Decimal(req['work_units'])/Decimal(WEIGHTS[workspace['plan']])
    conn.execute('UPDATE workspace_scheduler SET virtual_finish=%s WHERE workspace_id=%s AND task_queue=%s',(finish,workspace['id'],scheduler_key))
    conn.execute('UPDATE outbox SET virtual_finish=%s WHERE job_id=%s',(finish,job_id))

def claimable(conn,job,outbox):
    lock(conn)
    req=requirements(job['payload'])
    device=physical_device(job['payload'])
    if device is not None and (device_unavailable(device) or training_busy(conn,device)):return False
    # Persist old accepted jobs lazily; the accepted route is never changed.
    stored=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
    if stored:req=stored
    policy=conn.execute('SELECT * FROM resource_pools WHERE id=%s',(req['pool_id'],)).fetchone()
    if not policy:return False
    live=live_reservations(conn)
    rows=[row for row in live if row['pool_id']==req['pool_id']]
    clock=conn.execute('SELECT clock_timestamp() n').fetchone()['n']
    running=[row for row in rows if not row['done'] and row['lease_until'] is not None and row['lease_until']>clock and row['id']!=job['id']]
    if device is not None:
        # The transaction-wide capacity lock fences races between independent
        # logical lanes sharing an A100. Expired leases do not occupy a device;
        # an old lease being reclaimed is the same job, not another inference.
        physical_running=[row for row in live if not row['done'] and row['lease_until'] is not None
                          and row['lease_until']>clock and row['id']!=job['id']]
        if any(physical_device(row['payload'])==device for row in physical_running):return False
    if len(running)>=policy['max_running_jobs']:return False
    if sum(row['context_tokens'] for row in running)+req['context_tokens']>policy['max_running_tokens']:return False
    plan=conn.execute('SELECT plan FROM workspaces WHERE id=%s',(job['workspace_id'],)).fetchone()['plan']
    tier=config.PLANS[plan]['active_jobs']
    if sum(row['workspace_id']==job['workspace_id'] for row in running)>=tier:return False
    # Workers for speech and song/video share one physical GPU. An idle worker
    # cannot jump another lane's eligible head on that pool.
    waiting=[row for row in rows if not row['done'] and (row['lease_until'] is None or row['lease_until']<=clock)]
    def eligible(row):
        return (row['context_tokens']+sum(item['context_tokens'] for item in running)<=policy['max_running_tokens'] and sum(item['workspace_id']==row['workspace_id'] for item in running)<config.PLANS[row['plan']]['active_jobs'])
    waiting=[row for row in waiting if eligible(row)]
    if waiting and min(waiting,key=lambda row:(row['virtual_finish'],row['created_at'],row['id']))['id']!=job['id']:return False
    if device is not None and not _physical_head(conn,live,job,device,clock):return False
    if not stored:
        conn.execute('INSERT INTO job_capacity(job_id,pool_id,capability_id,task_queue,context_tokens,estimated_gpu_millis,work_units,policy_version) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(job['id'],req['pool_id'],req['capability_id'],outbox['task_queue'],req['context_tokens'],req['estimated_gpu_millis'],req['work_units'],policy['policy_version']))
    conn.execute('UPDATE resource_pools SET virtual_time=GREATEST(virtual_time,%s) WHERE id=%s',(outbox['virtual_finish'],req['pool_id']))
    return True

def _physical_head(conn,live,job,device,clock):
    """Preserve each pool's weighted head, then arbitrate shared devices by age.

    Pool virtual clocks can differ after years of independent use. Comparing
    their raw values would starve a newly colocated pool. Only eligible local
    heads compete, using their durable enqueue time across physical lanes.
    """
    policies={row['id']:row for row in conn.execute('SELECT * FROM resource_pools').fetchall()}
    heads={}
    running=[row for row in live if not row['done'] and row['lease_until'] is not None
             and row['lease_until']>clock and row['id']!=job['id']]
    for row in live:
        if row['done'] or row['lease_until'] is not None and row['lease_until']>clock:continue
        if physical_device(row['payload'])!=device:continue
        policy=policies.get(row['pool_id'])
        if policy is None:continue
        active=[item for item in running if item['pool_id']==row['pool_id']]
        if len(active)>=policy['max_running_jobs']:continue
        if row['context_tokens']+sum(item['context_tokens'] for item in active)>policy['max_running_tokens']:continue
        if sum(item['workspace_id']==row['workspace_id'] for item in active)>=config.PLANS[row['plan']]['active_jobs']:continue
        key=(row['virtual_finish'],row['created_at'],row['id'])
        if row['pool_id'] not in heads or key<heads[row['pool_id']][0]:heads[row['pool_id']]=(key,row)
    if not heads:return True
    first=min((item[1] for item in heads.values()),key=lambda row:(row['created_at'],row['id']))
    return first['id']==job['id']

def release(conn,job_id):
    conn.execute('UPDATE job_capacity SET released_at=COALESCE(released_at,now()) WHERE job_id=%s',(job_id,))

def snapshot(conn):
    rows=live_reservations(conn)
    result=[]
    for policy in conn.execute('SELECT * FROM resource_pools ORDER BY id').fetchall():
        active=[row for row in rows if row['pool_id']==policy['id']]
        result.append({**policy,'admitted_jobs':len(active),'admitted_tokens':sum(row['context_tokens'] for row in active),'admitted_estimated_gpu_millis':sum(row['estimated_gpu_millis'] for row in active)})
    return result
