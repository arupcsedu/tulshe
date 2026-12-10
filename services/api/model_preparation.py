"""Default-off, authenticated pre-quote readiness intents. No Docker lifecycle."""
from __future__ import annotations
from copy import deepcopy
from datetime import timedelta
import hashlib,json,os,re,stat
from pathlib import Path
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict
from typing import Literal
from . import config,identity
from .db import now,uid,digest,jsonb,audit,transaction
from .errors import fail
ROOT=config.ROOT
QUEUE_LOCK=7092141
MAX_PENDING=16
PROFILES={'text-qwen35-9b':('qwen35-9b-plain-v1','text','native-vllm-text'),
          'image-flux-klein-pair-edit':('flux-klein-pair-v1','image-pair','native-diffusers-pair-image'),
          'text-qwen38-27b-64k-bf16':('qwen38-27b-64k-bf16-v1','research64k-bf16','native-sglang-text-64k-bf16')}
LONG_CAPABILITY='text-qwen38-27b-64k-bf16'
BASE_PROFILES=frozenset(PROFILES)-{LONG_CAPABILITY}
TERMINAL={'ready','failed','expired'}
router=APIRouter()
class PreparationCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    capability_id:Literal['text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16']

def operator_settings():
    value=strict(private_bytes(ROOT/'.data/runtime-env.json'))
    if type(value)is not dict or any(type(k)is not str or type(v)is not str for k,v in value.items()):raise ValueError('operator_environment_schema')
    if value.get('DATABASE_URL',config.DATABASE_URL)!=config.DATABASE_URL or Path(value.get('TULSHE_DATA_ROOT',str(config.DATA_ROOT))).resolve()!=config.DATA_ROOT or value.get('TULSHE_GPU_PROFILE',os.getenv('TULSHE_GPU_PROFILE'))!='two-a100':raise ValueError('operator_environment_binding_changed')
    return value

def enabled():
    if os.getenv('TULSHE_MODEL_PREPARATION_ENABLED')!='1':return False
    try:return operator_settings().get('TULSHE_MODEL_PREPARATION_ENABLED')=='1'
    except (OSError,ValueError,TypeError):return False

def operator_binding():
    settings=operator_settings()
    keys=('TULSHE_TEXT_ENABLED','TULSHE_IMAGE_PAIR_ENABLED','TULSHE_TEXT_RUNTIME_FILE','TULSHE_IMAGE_PAIR_RUNTIME_FILE',
          'TULSHE_SGLANG_TEXT_64K_BF16_ENABLED','TULSHE_RESEARCH64K_BF16_RUNTIME_FILE','TULSHE_RESEARCH64K_BF16_TOKEN_FILE')
    return digest({'database_url_sha256':hashlib.sha256(config.DATABASE_URL.encode()).hexdigest(),'data_root':str(config.DATA_ROOT),'gpu_profile':'two-a100',**{key:settings.get(key)for key in keys}})

def configured_profiles():
    # An optional, default-off profile never becomes a prerequisite of the two
    # original preparation paths. Its own exact authority is checked separately.
    return BASE_PROFILES|({LONG_CAPABILITY}if operator_settings().get('TULSHE_SGLANG_TEXT_64K_BF16_ENABLED')=='1'else set())

def inventory_path():return Path(os.getenv('TULSHE_MODEL_PREPARATION_INVENTORY_FILE',str(ROOT/'.data/model-preparation/inventory.json')))
def private_bytes(path,maximum=262144):
    path=Path(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        a=os.fstat(stream.fileno())
        if path.resolve()!=path or not stat.S_ISREG(a.st_mode)or a.st_uid!=os.getuid()or a.st_nlink!=1 or stat.S_IMODE(a.st_mode)&0o077 or not 0<a.st_size<=maximum:raise ValueError('private_input_required')
        raw=stream.read(maximum+1);b=os.fstat(stream.fileno());c=path.lstat();fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        if tuple(getattr(a,k)for k in fields)!=tuple(getattr(b,k)for k in fields)or tuple(getattr(b,k)for k in fields)!=tuple(getattr(c,k)for k in fields)or len(raw)!=a.st_size:raise ValueError('private_input_changed')
    return raw

def strict(raw):
    def pairs(rows):
        value={}
        for k,v in rows:
            if k in value:raise ValueError('duplicate_key')
            value[k]=v
        return value
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(ValueError('nonfinite')))

def main_identity(conn):
    from psycopg.conninfo import conninfo_to_dict
    if config.DATA_ROOT!=ROOT/'.data' or os.getenv('TULSHE_GPU_PROFILE')!='two-a100':raise ValueError('main_operator_scope_required')
    if any(os.getenv(k)for k in ('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE','PGHOST','PGPORT','PGDATABASE','PGUSER')):raise ValueError('alternate_pg_route')
    info=conninfo_to_dict(config.DATABASE_URL)
    if not(set(info)<={'host','port','user','dbname','password','connect_timeout','sslmode','application_name'}and info.get('host')=='127.0.0.1'and info.get('port')=='55432'and info.get('user')==info.get('dbname')=='tulshe'):raise ValueError('main_operator_database_required')
    row=conn.execute('SELECT current_database() database,current_user owner,(SELECT system_identifier::text FROM pg_control_system()) system_identifier').fetchone()
    if row['database']!='tulshe'or row['owner']!='tulshe':raise ValueError('main_database_identity_changed')
    return {'host':'127.0.0.1','port':55432,**row}

def control_sources():
    files=('infra/gpu/two_a100.py','services/api/model_preparation.py','services/api/model_preparation_worker.py')
    return digest({name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in files})

def runtime_profile(capability_id):
    """Cold configuration eligibility; never substitutes for live health."""
    if capability_id not in PROFILES:raise ValueError('unsupported_preparation')
    profile,key,route=PROFILES[capability_id];settings=operator_settings()
    if capability_id=='text-qwen35-9b':
        from services.workers import text_registry as registry
        from services.workers.text_adapter import RuntimeConfig
        if os.getenv('TULSHE_TEXT_ENABLED')!='1'or settings.get('TULSHE_TEXT_ENABLED')!='1':raise ValueError('model_disabled')
        cfg=registry.configuration();RuntimeConfig(**{k:v for k,v in cfg.items()if k in RuntimeConfig.__dataclass_fields__})
        if cfg.get('model_id')!=registry.MODEL_ID or cfg.get('release_id')!=registry.RELEASE_ID or len(registry.token())<32:raise ValueError('text_profile_unavailable')
        pins={k:cfg[source]for k,source in {'model_id':'model_id','release_id':'release_id','checkpoint_digest':'checkpoint_digest','runtime_image_digest':'image_digest','tokenizer_digest':'tokenizer_digest','template_digest':'template_digest','upstream_revision':'upstream_revision'}.items()}
    elif capability_id=='text-qwen38-27b-64k-bf16':
        from services.workers import sglang64k_text as long,text_registry
        if settings.get(long.ENABLE_FLAG)!='1':raise ValueError('model_disabled')
        cfg=long.configuration()
        if len(text_registry.token(long.RUNTIME_PROFILE))<32:raise ValueError('text_profile_unavailable')
        pins={k:cfg[source]for k,source in {'model_id':'model_id','release_id':'release_id','checkpoint_digest':'checkpoint_digest','runtime_image_digest':'image_digest','tokenizer_digest':'tokenizer_digest','template_digest':'template_digest','upstream_revision':'upstream_revision'}.items()}
        pins['text_profile_sha256']=cfg['text_profile_sha256']
    else:
        from services.workers.image import pair_client
        if os.getenv('TULSHE_IMAGE_PAIR_ENABLED')!='1'or settings.get('TULSHE_IMAGE_PAIR_ENABLED')!='1':raise ValueError('model_disabled')
        cfg,_=pair_client.configuration();pins={k:cfg[k]for k in pair_client.PINS}
    if not re.fullmatch('sha256:[a-f0-9]{64}',str(pins['runtime_image_digest'])):raise ValueError('model_image_unpinned')
    return {'profile_id':profile,'capability_id':capability_id,'controller_key':key,'physical_device':0,'route':route,'pins':pins}

def inventory(conn):
    path=inventory_path()
    if path.resolve()!=path or not path.is_relative_to(ROOT/'.data/model-preparation'):raise ValueError('operator_inventory_scope')
    raw=private_bytes(path);value=strict(raw)
    if set(value)!={'schema_version','database','controller_state','control_sources_sha256','operator_binding_sha256','profiles'}or value['schema_version']!='model-preparation-inventory-v1':raise ValueError('inventory_schema')
    if value['database']!=main_identity(conn)or value['controller_state']!={'directory':str(ROOT/'.data/two-a100'),'layout':str(ROOT/'infra/gpu/two-a100.json')}or value['control_sources_sha256']!=control_sources()or value['operator_binding_sha256']!=operator_binding():raise ValueError('operator_inventory_changed')
    if set(value['profiles'])!=configured_profiles():raise ValueError('closed_preparation_inventory')
    return value,hashlib.sha256(raw).hexdigest()

def assert_installed(profile):
    deployment=strict(private_bytes(ROOT/'.data/two-a100/applied.json'))
    record=deployment.get('cells',{}).get(profile['controller_key'])
    if deployment.get('profile')!='two-a100'or type(record)is not dict or type(record.get('assigned_device'))is not int or record['assigned_device']!=0 or any(record.get(k)!=v for k,v in profile['cell'].items()):raise ValueError('installed_cell_changed')

def resolve(conn,workspace,capability_id):
    if not enabled():fail(503,'model_preparation_disabled','Model preparation is unavailable. No credits were reserved.')
    try:
        expected=runtime_profile(capability_id);value,inventory_sha=inventory(conn);profile=value['profiles'][capability_id]
        if set(profile)!={'profile_id','capability_id','controller_key','physical_device','route','pins','cell'}or any(profile.get(k)!=v for k,v in expected.items()):raise ValueError('preparation_profile_changed')
        cell=profile['cell']
        if set(cell)!={'id','image','fingerprint'}or not re.fullmatch('[a-f0-9]{64}',cell['id'])or not re.fullmatch('[a-f0-9]{64}',cell['fingerprint'])or cell['image']!=profile['pins']['runtime_image_digest']:raise ValueError('installed_cell_unavailable')
        assert_installed(profile)
    except (OSError,ValueError,TypeError,KeyError):fail(503,'model_preparation_unavailable','This exact model cannot be prepared in this deployment. No credits were reserved.')
    from .operations import assert_route
    assert_route(conn,{'id':capability_id,'route':profile['route'],**profile['pins']})
    return deepcopy(profile),inventory_sha

def decorate(conn,workspace,feed):
    if not enabled():return feed
    result=deepcopy(feed)
    for cap in result['capabilities']:
        if cap['id']not in PROFILES or cap.get('available')is not False or cap.get('unavailable_code')not in{None,'route_unavailable'}:continue
        try:profile,_=resolve(conn,workspace,cap['id'])
        except Exception:continue
        cap['preparation']={'available':True,'profile_id':profile['profile_id'],'estimated_wait_seconds':600,'max_wait_seconds':900}
    return result

def live(profile,*,transport=None):
    """Fresh exact health, independent of catalog caches; no inference request."""
    try:
        if runtime_profile(profile['capability_id'])!={k:v for k,v in profile.items()if k!='cell'}:return False
    except (OSError,ValueError,TypeError,KeyError):return False
    if profile['controller_key']=='image-pair':
        from services.workers.image import pair_client,pair_catalog
        info=pair_client.status(_transport=transport);cap=pair_catalog.capability(1,health=info)
        return cap.get('available')is True and all(cap.get(k)==v for k,v in profile['pins'].items())
    import httpx
    from services.workers import text_registry as registry
    try:
        long=profile['controller_key']=='research64k-bf16'
        cfg=registry.configuration('research64k_bf16')if long else registry.configuration()
        headers={'Authorization':'Bearer '+(registry.token('research64k_bf16')if long else registry.token())}
        with httpx.Client(base_url=cfg['base_url'],headers=headers,timeout=.75,trust_env=False,follow_redirects=False,transport=transport)as client:
            health=client.get('/health');models=client.get('/v1/models')
            if long:
                tokenizer=client.post(cfg['tokenizer_base_url']+'/tokenize',json={'model':profile['pins']['model_id'],
                    'messages':[{'role':'user','content':'Ready'}],'add_generation_prompt':True,'add_special_tokens':False,'chat_template_kwargs':{'enable_thinking':False}})
                tokenized=tokenizer.json()
                if tokenizer.status_code!=200 or tokenized.get('max_model_len')!=65536 or type(tokenized.get('count'))is not int or not 0<tokenized['count']<128:return False
        rows=models.json().get('data',[])
        return health.status_code==models.status_code==200 and type(rows)is list and any(type(row)is dict and row.get('id')==profile['pins']['model_id']for row in rows)
    except (httpx.HTTPError,OSError,ValueError,KeyError,TypeError):return False

def assert_live_for_quote(conn,workspace,cap):
    if not enabled()or cap.get('id')not in PROFILES:return
    profile,_=resolve(conn,workspace,cap['id'])
    if not live(profile):fail(503,'route_unavailable','The exact model is no longer ready. Prepare it before creating. No credits were reserved.')
    if any(cap.get(k)!=v for k,v in profile['pins'].items()):fail(503,'release_retired','The selected model identity changed. Refresh models before creating.')

def public(row):
    state=row['state'];error=row['error']
    if state=='queued'and row['queued_until']<=now():state='expired';error={'code':'preparation_expired','message':'The model was not prepared before the waiting limit. No credits were reserved.'}
    if state=='preparing'and row['expires_at']<=now():state='uncertain';error={'code':'preparation_reconciliation_required','message':'The original model preparation exceeded its waiting limit. Check the original request; no credits were reserved.'}
    return {'schema_version':'1.0.0',**{k:row[k]for k in('id','workspace_id','capability_id','profile_id','created_at','expires_at','ready_until')},'state':state,'error':error,'generation_calls':0,'credits_reserved':0}

def accept(conn,workspace,user,body,key):
    if type(key)is not str or not re.fullmatch('[a-zA-Z0-9_.:-]{16,160}',key):fail(422,'idempotency_key_required','Use one original preparation key for retries.')
    request_hash=digest(body)
    old=conn.execute('SELECT * FROM model_preparations WHERE workspace_id=%s AND idempotency_key=%s',(workspace['id'],key)).fetchone()
    if old:
        if old['user_id']!=user['user_id']:fail(404,'not_found','Model preparation is unavailable.')
        if old['request_hash']!=request_hash:fail(409,'idempotency_conflict','This preparation key belongs to a different model.')
        return public(old)
    conn.execute('SELECT pg_advisory_xact_lock(%s)',(QUEUE_LOCK,))
    old=conn.execute('SELECT * FROM model_preparations WHERE workspace_id=%s AND idempotency_key=%s FOR UPDATE',(workspace['id'],key)).fetchone()
    if old:
        if old['user_id']!=user['user_id']:fail(404,'not_found','Model preparation is unavailable.')
        if old['request_hash']!=request_hash:fail(409,'idempotency_conflict','This preparation key belongs to a different model.')
        return public(old)
    from .operations import assert_writer
    assert_writer(conn);profile,inventory_sha=resolve(conn,workspace,body['capability_id'])
    conn.execute("UPDATE model_preparations SET state='expired',finished_at=now(),error=%s WHERE state='queued' AND queued_until<=now()",(jsonb({'code':'preparation_expired','message':'The model preparation waiting limit expired. No credits were reserved.'}),))
    if conn.execute("SELECT 1 FROM model_preparations WHERE workspace_id=%s AND state IN ('queued','preparing','uncertain') LIMIT 1",(workspace['id'],)).fetchone():fail(409,'model_preparation_pending','Recover the original model preparation before starting another.')
    if conn.execute("SELECT count(*) n FROM model_preparations WHERE state IN ('queued','preparing','uncertain')").fetchone()['n']>=MAX_PENDING:fail(429,'model_preparation_overloaded','Model preparation is busy. Retry later with this same key.',retry_after_seconds=5)
    if conn.execute("SELECT count(*) n FROM model_preparations WHERE workspace_id=%s AND created_at>now()-interval '1 hour'",(workspace['id'],)).fetchone()['n']>=8:fail(429,'model_preparation_rate_limited','The model preparation limit was reached. Try later.',retry_after_seconds=300)
    row=conn.execute("INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state) VALUES(%s,%s,%s,%s,%s,%s,%s,0,%s,%s,'queued') RETURNING *",(uid('prepare'),workspace['id'],user['user_id'],key,request_hash,body['capability_id'],profile['profile_id'],inventory_sha,jsonb(profile))).fetchone()
    audit(conn,workspace['id'],user['user_id'],'model.preparation_requested',row['id'],{'capability_id':profile['capability_id'],'inventory_sha256':inventory_sha})
    return public(row)

@router.post('/v1/model-preparations',status_code=202)
def create_preparation(body:PreparationCreate,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request,write=True)
        return accept(conn,workspace,user,body.model_dump(),request.headers.get('idempotency-key'))

@router.get('/v1/model-preparations/{preparation_id}')
def get_preparation(preparation_id:str,request:Request):
    with transaction()as conn:
        user,workspace=identity.scoped(conn,request)
        row=conn.execute('SELECT * FROM model_preparations WHERE workspace_id=%s AND user_id=%s AND id=%s',(workspace['id'],user['user_id'],preparation_id)).fetchone()
        if not row:fail(404,'not_found','Model preparation is unavailable.')
        return public(row)
