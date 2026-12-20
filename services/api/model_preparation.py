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
RATE_KEY='TULSHE_MODEL_PREPARATION_REQUESTS_PER_HOUR'
PROFILES={'text-qwen35-9b':('qwen35-9b-plain-v1','text','native-vllm-text'),
          'image-flux-klein-pair-edit':('flux-klein-pair-v1','image-pair','native-diffusers-pair-image'),
          'text-qwen38-27b-64k-bf16':('qwen38-27b-64k-bf16-v1','research64k-bf16','native-sglang-text-64k-bf16'),
          'image-flux-klein':('flux-klein-base-v1','image','native-diffusers-image'),
          'image-flux-klein-edit':('flux-klein-reference-v1','image-reference','native-diffusers-image'),
          'song-acestep15':('acestep15-song-v1','music','native-acestep-music'),
          'video-kandinsky6-lite':('kandinsky6-lite-video-v1','video','native-kandinsky6-video'),
          'video-kandinsky-native720':('kandinsky6-native720-v1','video-native720','native-kandinsky-video-hd'),
          'video-wan22-performer':('wan22-performer-v1','wan','native-conditioned-video'),
          'video-ltx25-audio':('ltx25-audio-v1','ltx25','native-conditioned-video'),
          'video-ltx25':('ltx25-formats-v2','story-ltx','native-story-video'),
          'video-wan22':('wan22-ti2v-formats-v2','story-wan','native-story-video')}
LONG_CAPABILITY='text-qwen38-27b-64k-bf16'
WAN_CAPABILITY='video-wan22-performer'
WAN_TARGET='wan22-performer'
LTX_CAPABILITY='video-ltx25-audio'
LTX_TARGET='ltx25-audio'
STORY_CAPABILITIES=frozenset({'video-ltx25','video-wan22'})
BASE_PROFILES=frozenset({'text-qwen35-9b','image-flux-klein-pair-edit'})
OPTIONAL_FLAGS={LONG_CAPABILITY:'TULSHE_SGLANG_TEXT_64K_BF16_ENABLED',
                'image-flux-klein':'TULSHE_IMAGE_ENABLED','image-flux-klein-edit':'TULSHE_IMAGE_ENABLED','song-acestep15':'TULSHE_MUSIC_ENABLED',
                'video-kandinsky6-lite':'TULSHE_VIDEO_ENABLED','video-kandinsky-native720':'TULSHE_VIDEO_HD_720_ENABLED',
                WAN_CAPABILITY:'TULSHE_WAN_PREPARATION_ENABLED',LTX_CAPABILITY:'TULSHE_LTX_PREPARATION_ENABLED','video-ltx25':'TULSHE_STORY_LTX_ENABLED','video-wan22':'TULSHE_STORY_WAN_ENABLED'}
DEVICES={ident:4 if key in {'music','video','video-native720','wan','ltx25','story-ltx','story-wan'} else 0 for ident,(_,key,_)in PROFILES.items()}
TERMINAL={'ready','failed','expired'}
router=APIRouter()
class PreparationCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    capability_id:Literal['text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16',
                          'image-flux-klein','image-flux-klein-edit','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720',
                          'video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22']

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
          'TULSHE_SGLANG_TEXT_64K_BF16_ENABLED','TULSHE_RESEARCH64K_BF16_RUNTIME_FILE','TULSHE_RESEARCH64K_BF16_TOKEN_FILE',
          'TULSHE_IMAGE_ENABLED','TULSHE_IMAGE_URL','TULSHE_IMAGE_TOKEN_FILE','TULSHE_MUSIC_ENABLED','TULSHE_MUSIC_URL',
          'TULSHE_VIDEO_ENABLED','TULSHE_VIDEO_URL','TULSHE_MEDIA_TOKEN_FILE','TULSHE_VIDEO_HD_720_ENABLED',
          'TULSHE_VIDEO_HD_720_RUNTIME_FILE','TULSHE_WAN_PREPARATION_ENABLED','TULSHE_LTX_PREPARATION_ENABLED','TULSHE_CONDITIONED_RUNTIME_FILE','TULSHE_STORY_LTX_ENABLED','TULSHE_STORY_WAN_ENABLED','TULSHE_STORY_VIDEO_RUNTIME_FILE',RATE_KEY)
    return digest({'database_url_sha256':hashlib.sha256(config.DATABASE_URL.encode()).hexdigest(),'data_root':str(config.DATA_ROOT),'gpu_profile':'two-a100',**{key:settings.get(key)for key in keys}})

def requests_per_hour():
    """Production stays at eight; a private development override is bounded."""
    if config.PROFILE!='cpu-dev':return 8
    try:
        current=operator_settings().get(RATE_KEY,'8');loaded=os.getenv(RATE_KEY,'8')
        if loaded!=current or re.fullmatch(r'(?:[89]|[1-5][0-9]|6[0-4])',loaded)is None:
            raise ValueError('development_preparation_rate_changed')
        return int(loaded)
    except (OSError,ValueError,TypeError):
        fail(503,'model_preparation_policy_unavailable','The private development preparation policy needs an operator refresh. No credits were reserved.')

def configured_profiles():
    # An optional, default-off profile never becomes a prerequisite of the two
    # original preparation paths. Its own exact authority is checked separately.
    settings=operator_settings()
    return BASE_PROFILES|{ident for ident,flag in OPTIONAL_FLAGS.items()if settings.get(flag)=='1'}

def inventory_path():return Path(os.getenv('TULSHE_MODEL_PREPARATION_INVENTORY_FILE',str(ROOT/'.data/model-preparation/inventory.json')))

def unavailable_optional(capability_id):
    """Explicit cold-discovery failure; this record can never admit a model."""
    if capability_id not in OPTIONAL_FLAGS:raise ValueError('required_preparation_profile_unavailable')
    return {'capability_id':capability_id,'available':False,'reason_code':'optional_configuration_unverified'}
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

def profile_device(profile):
    device=profile.get('physical_device')
    if type(device)is not int or device not in {0,4} or DEVICES.get(profile.get('capability_id'))!=device:
        raise ValueError('preparation_gpu_outside_scope')
    return device

def installed_record(key,device):
    deployment=strict(private_bytes(ROOT/'.data/two-a100/applied.json'))
    record=deployment.get('cells',{}).get(key)
    if (deployment.get('profile')!='two-a100' or type(record)is not dict or
        type(record.get('assigned_device'))is not int or record['assigned_device']!=device or
        not re.fullmatch('sha256:[a-f0-9]{64}',str(record.get('image')))):
        raise ValueError('installed_cell_changed')
    return record

def private_service(settings,kind):
    """Canonical configured origin/identity for health only; never inference."""
    image=kind in {'image','image-reference'}
    url_key={'image':'TULSHE_IMAGE_URL','image-reference':'TULSHE_IMAGE_URL','music':'TULSHE_MUSIC_URL','video':'TULSHE_VIDEO_URL'}[kind]
    endpoint='http://127.0.0.1:'+{'image':'18101','image-reference':'18101','music':'18105','video':'18106'}[kind]
    token_key='TULSHE_IMAGE_TOKEN_FILE'if image else'TULSHE_MEDIA_TOKEN_FILE'
    default=str(ROOT/('.data/image-runtime.token'if image else'.data/media-runtime.token'))
    if os.getenv(url_key,endpoint)!=endpoint or settings.get(url_key,endpoint)!=endpoint:
        raise ValueError('preparation_service_origin_changed')
    path=os.getenv(token_key,default)
    if settings.get(token_key,default)!=path:raise ValueError('preparation_service_identity_changed')
    secret=private_bytes(Path(path),4096).decode('ascii').strip()
    if not 32<=len(secret)<=4096 or any(not 33<=ord(c)<=126 for c in secret):raise ValueError('private_service_identity_unavailable')
    return endpoint,secret

def wan_configuration(settings):
    """Exact licensed installed S2V authority, without health or model loading.

    Cold discovery never admits plain text-to-video or substitutes a public WAN
    checkpoint. The unchanged native runtime still verifies its read-only model
    and source snapshot at load, and the controller attests the installed cell.
    """
    from services.workers.media.native import conditioned_registry as registry
    from services.workers.media.native.validation import MediaError
    flag=OPTIONAL_FLAGS[WAN_CAPABILITY]
    if settings.get(flag)!='1'or os.getenv(flag)!='1':raise ValueError('model_disabled')
    runtime=os.getenv('TULSHE_CONDITIONED_RUNTIME_FILE')
    if not runtime or settings.get('TULSHE_CONDITIONED_RUNTIME_FILE')!=runtime:raise ValueError('conditioned_authority_changed')
    path=Path(runtime)
    if not path.is_relative_to(ROOT/'.data'):raise ValueError('conditioned_authority_scope')
    value=strict(private_bytes(path))
    if type(value)is not dict or value.get('schema_version')!='1.0.0':raise ValueError('conditioned_authority_schema')
    targets=value.get('targets')
    if type(targets)is not dict:raise ValueError('conditioned_authority_schema')
    target=targets.get(WAN_TARGET)
    if type(target)is not dict or target.get('enabled')is not True:raise ValueError('model_disabled')
    token=Path(target.get('token_file',''))
    if token!=ROOT/'.data/conditioned-wan/service.token':raise ValueError('conditioned_identity_changed')
    secret=private_bytes(token,4096).decode('ascii').strip()
    if not 32<=len(secret)<=4096 or any(not 33<=ord(c)<=126 for c in secret):raise ValueError('private_service_identity_unavailable')
    try:cfg,configured_secret=registry.configuration(WAN_TARGET,runtime_file=path)
    except MediaError:raise ValueError('conditioned_authority_unavailable')from None
    if configured_secret!=secret or cfg.get('base_url')!='http://127.0.0.1:18110'or cfg.get('resource_pool_id')!='gpu-image'or cfg.get('max_execution_seconds')!=registry.execution_seconds(WAN_TARGET):raise ValueError('conditioned_authority_changed')
    # Check exact operator launch authorization too. No checkpoint download,
    # license acceptance or performer consent can be inferred from cold setup.
    launch=strict(private_bytes(ROOT/'.data/conditioned-wan/profile.json'))
    expected={'target':WAN_TARGET,'model_path':'/models','source_path':'/opt/wan-src',
              'checkpoint_digest':cfg['checkpoint_digest'],'enabled':True,'license_approved':True,'execution_approved':True}
    if type(launch)is not dict or set(launch)!=set(expected)or any(type(launch[k])is not type(v)or launch[k]!=v for k,v in expected.items()):raise ValueError('conditioned_launch_authority_changed')
    if installed_record('wan',4)['image']!=cfg['runtime_image_digest']:raise ValueError('installed_cell_changed')
    return cfg,secret

def ltx_configuration(settings):
    """Exact approved six-component LTX authority; cold discovery never loads it."""
    from services.workers.media.native import conditioned_registry as registry,conditioned_ltx_profile as ltx
    from services.workers.media.native.validation import MediaError
    flag=OPTIONAL_FLAGS[LTX_CAPABILITY]
    if settings.get(flag)!='1'or os.getenv(flag)!='1':raise ValueError('model_disabled')
    runtime=os.getenv('TULSHE_CONDITIONED_RUNTIME_FILE')
    if not runtime or settings.get('TULSHE_CONDITIONED_RUNTIME_FILE')!=runtime:raise ValueError('conditioned_authority_changed')
    path=Path(runtime)
    if not path.is_relative_to(ROOT/'.data'):raise ValueError('conditioned_authority_scope')
    value=strict(private_bytes(path));targets=value.get('targets')if type(value)is dict else None
    if type(value)is not dict or value.get('schema_version')!='1.0.0'or type(targets)is not dict:raise ValueError('conditioned_authority_schema')
    target=targets.get(LTX_TARGET)
    if type(target)is not dict or target.get('enabled')is not True:raise ValueError('model_disabled')
    token=Path(target.get('token_file',''))
    if token!=ROOT/'.data/conditioned-ltx25/service.token':raise ValueError('conditioned_identity_changed')
    secret=private_bytes(token,4096).decode('ascii').strip()
    if not 32<=len(secret)<=4096 or any(not 33<=ord(c)<=126 for c in secret):raise ValueError('private_service_identity_unavailable')
    try:cfg,configured_secret=registry.configuration(LTX_TARGET,runtime_file=path)
    except MediaError:raise ValueError('conditioned_authority_unavailable')from None
    if cfg!=target or configured_secret!=secret or cfg.get('base_url')!='http://127.0.0.1:'+str(ltx.PORT)or cfg.get('resource_pool_id')!=ltx.RESOURCE_POOL_ID or cfg.get('max_execution_seconds')!=ltx.MAX_EXECUTION_SECONDS:raise ValueError('conditioned_authority_changed')
    launch=strict(private_bytes(ROOT/'.data/conditioned-ltx25/profile.json'))
    expected={'target':LTX_TARGET,'model_path':'/models','source_path':'/opt/ltx-src','checkpoint_digest':ltx.CHECKPOINT_DIGEST,
              'enabled':True,'license_approved':True,'execution_approved':True,'component_files':dict(ltx.COMPONENT_FILES)}
    if type(launch)is not dict or set(launch)!=set(expected)or any(type(launch[k])is not type(v)or launch[k]!=v for k,v in expected.items()):raise ValueError('conditioned_launch_authority_changed')
    if installed_record('ltx25',4)['image']!=cfg['runtime_image_digest']:raise ValueError('installed_cell_changed')
    return cfg,secret

def story_configuration(settings,capability_id):
    """Exact stopped-cell authority; this performs no HTTP or model loading."""
    from services.workers.media.native import story_video_spec as story
    from services.workers.media.native.validation import MediaError
    profile=story.profile(capability_id);flag=profile['flag']
    if settings.get(flag)!='1'or os.getenv(flag)!='1':raise ValueError('model_disabled')
    canonical=ROOT/'.data/story-video/runtime.json';runtime=os.getenv(story.RUNTIME_KEY)
    if runtime!=str(canonical)or settings.get(story.RUNTIME_KEY)!=runtime:raise ValueError('story_authority_changed')
    value=strict(private_bytes(canonical))
    if type(value)is not dict or set(value)!={'schema_version','targets'}or value.get('schema_version')!='1.0.0'or type(value.get('targets'))is not dict:raise ValueError('story_authority_schema')
    target=value['targets'].get(profile['target'])
    if type(target)is not dict or target.get('enabled')is not True:raise ValueError('model_disabled')
    folder=ROOT/'.data/story-video'/profile['engine'];token=folder/'service.token'
    if target.get('token_file')!=str(token):raise ValueError('story_identity_changed')
    secret=private_bytes(token,4096).decode('ascii').strip()
    if not 32<=len(secret)<=4096 or any(not 33<=ord(c)<=126 for c in secret):raise ValueError('story_identity_changed')
    try:cfg,configured_secret=story.configuration(capability_id,runtime_file=canonical)
    except MediaError:raise ValueError('story_authority_unavailable')from None
    if cfg!=target or configured_secret!=secret or cfg!=story.runtime_target(capability_id,cfg['runtime_image_digest'],str(token),enabled=True):raise ValueError('story_authority_changed')
    launch=strict(private_bytes(folder/'profile.json'));expected=story.launch_profile(capability_id)
    if type(launch)is not dict or set(launch)!=set(expected)or any(type(launch[k])is not type(v)or launch[k]!=v for k,v in expected.items()):raise ValueError('story_launch_authority_changed')
    if installed_record(profile['controller_key'],4)['image']!=cfg['runtime_image_digest']:raise ValueError('installed_cell_changed')
    return cfg,secret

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
    elif capability_id=='image-flux-klein-pair-edit':
        from services.workers.image import pair_client
        if os.getenv('TULSHE_IMAGE_PAIR_ENABLED')!='1'or settings.get('TULSHE_IMAGE_PAIR_ENABLED')!='1':raise ValueError('model_disabled')
        cfg,_=pair_client.configuration();pins={k:cfg[k]for k in pair_client.PINS}
    elif capability_id=='video-kandinsky-native720':
        from services.workers.media.native import video_hd
        flag=OPTIONAL_FLAGS[capability_id]
        if os.getenv(flag)!='1'or settings.get(flag)!='1':raise ValueError('model_disabled')
        cfg,_=video_hd.configuration(capability_id)
        pins={k:cfg[k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','upstream_revision')}
    elif capability_id in STORY_CAPABILITIES:
        cfg,_=story_configuration(settings,capability_id)
        pins={k:cfg[k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','upstream_revision','adapter_digest')}
        pins['conditioning_adapter_digest']=cfg['adapter_digest']
    elif capability_id==WAN_CAPABILITY:
        cfg,_=wan_configuration(settings)
        pins={k:cfg[k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','upstream_revision')}
        pins['conditioning_adapter_digest']=cfg['adapter_digest']
    elif capability_id==LTX_CAPABILITY:
        cfg,_=ltx_configuration(settings)
        pins={k:cfg[k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','upstream_revision')}
        pins['conditioning_adapter_digest']=cfg['adapter_digest']
    else:
        flag=OPTIONAL_FLAGS[capability_id]
        if os.getenv(flag)!='1'or settings.get(flag)!='1':raise ValueError('model_disabled')
        if capability_id in {'image-flux-klein','image-flux-klein-edit'}:
            from services.workers.image.registry import MODELS
            model=MODELS[capability_id];private_service(settings,key)
            pins={'model_id':model['model_id'],'release_id':model['release_id'],
                  'checkpoint_digest':model['checkpoint_digest'],'upstream_revision':model['revision']}
            if capability_id=='image-flux-klein-edit':
                from services.workers.image.reference import source_digest
                pins['conditioning_adapter_digest']=source_digest()
        else:
            from services.workers.media.native import music,video
            model=music if capability_id=='song-acestep15'else video
            private_service(settings,key)
            pins={'model_id':model.MODEL,'release_id':model.RELEASE,'checkpoint_digest':model.CHECKPOINT,'upstream_revision':model.REVISION}
        pins['runtime_image_digest']=installed_record(key,DEVICES[capability_id])['image']
    if not re.fullmatch('sha256:[a-f0-9]{64}',str(pins['runtime_image_digest'])):raise ValueError('model_image_unpinned')
    return {'profile_id':profile,'capability_id':capability_id,'controller_key':key,'physical_device':DEVICES[capability_id],'route':route,'pins':pins}

def inventory(conn):
    path=inventory_path()
    if path.resolve()!=path or not path.is_relative_to(ROOT/'.data/model-preparation'):raise ValueError('operator_inventory_scope')
    raw=private_bytes(path);value=strict(raw)
    if set(value)!={'schema_version','database','controller_state','control_sources_sha256','operator_binding_sha256','profiles'}or value['schema_version']!='model-preparation-inventory-v1':raise ValueError('inventory_schema')
    if value['database']!=main_identity(conn)or value['controller_state']!={'directory':str(ROOT/'.data/two-a100'),'layout':str(ROOT/'infra/gpu/two-a100.json')}or value['control_sources_sha256']!=control_sources()or value['operator_binding_sha256']!=operator_binding():raise ValueError('operator_inventory_changed')
    if set(value['profiles'])!=configured_profiles():raise ValueError('closed_preparation_inventory')
    for ident,profile in value['profiles'].items():
        if type(profile)is dict and 'available'in profile:
            if ident not in OPTIONAL_FLAGS or type(profile.get('available'))is not bool or profile['available']is not False or profile!=unavailable_optional(ident):raise ValueError('unavailable_preparation_profile_changed')
    return value,hashlib.sha256(raw).hexdigest()

def assert_installed(profile):
    record=installed_record(profile['controller_key'],profile_device(profile))
    if any(record.get(k)!=v for k,v in profile['cell'].items()):raise ValueError('installed_cell_changed')

def public_pins(pins):
    # Runtime health/config calls this upstream_revision; catalog capabilities
    # consistently publish the checkpoint revision under this public name.
    return {('checkpoint_revision'if key=='upstream_revision'else key):value for key,value in pins.items()}

def resolve(conn,workspace,capability_id):
    if not enabled():fail(503,'model_preparation_disabled','Model preparation is unavailable. No credits were reserved.')
    if capability_id in {'video-kandinsky6-lite','video-kandinsky-native720',WAN_CAPABILITY,LTX_CAPABILITY,*STORY_CAPABILITIES}and workspace.get('plan')not in {'creator','pro','team','enterprise'}:
        fail(403,'entitlement_required','A paid plan is required for this video model. No credits were reserved.')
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
        # Cold health does not provide an image pin. Only the operator's exact
        # installed inventory may fill it; a conflicting release never changes.
        fields=public_pins(profile['pins'])
        if any(cap.get(k)is not None and cap[k]!=v for k,v in fields.items()):continue
        cap.update(fields)
        cap['preparation']={'available':True,'profile_id':profile['profile_id'],'estimated_wait_seconds':600,'max_wait_seconds':1800 if cap['id']in STORY_CAPABILITIES else 900}
    from . import routing
    result['routing']=routing.preview(result['capabilities'])
    return result

def live(profile,*,transport=None):
    """Fresh exact health, independent of catalog caches; no inference request."""
    try:
        if runtime_profile(profile['capability_id'])!={k:v for k,v in profile.items()if k!='cell'}:return False
    except (OSError,ValueError,TypeError,KeyError):return False
    if profile['controller_key']=='image-pair':
        from services.workers.image import pair_client,pair_catalog
        info=pair_client.status(_transport=transport);cap=pair_catalog.capability(1,health=info)
        return cap.get('available')is True and all(cap.get(k)==v for k,v in public_pins(profile['pins']).items())
    if profile['controller_key']in {'story-ltx','story-wan'}:
        import httpx
        from services.workers.media.native import story_video_spec as story
        try:
            cfg,secret=story_configuration(operator_settings(),profile['capability_id'])
            with httpx.Client(timeout=.75,trust_env=False,follow_redirects=False,transport=transport)as client:
                response=client.get(cfg['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret})
            return response.status_code==200 and story.health_matches(response.json(),profile['capability_id'],cfg)
        except (OSError,ValueError,TypeError,KeyError,httpx.HTTPError):return False
    if profile['controller_key']=='wan':
        import httpx
        from services.workers.media.native.conditioned import TARGETS
        try:
            cfg,secret=wan_configuration(operator_settings())
            with httpx.Client(timeout=.75,trust_env=False,follow_redirects=False,transport=transport)as client:
                response=client.get(cfg['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret})
            health=response.json()
            expected={('adapter_digest'if key=='conditioning_adapter_digest'else key):value for key,value in profile['pins'].items()}
            expected.update(target=WAN_TARGET,capability_id=WAN_CAPABILITY,qualified=False,synthetic=False,
                            resource_pool_id='gpu-image',max_execution_seconds=3000,environment_profile='gpu-staging',
                            native_source_revision=TARGETS[WAN_TARGET]['source_revision'])
            return response.status_code==200 and type(health)is dict and health.get('ready')is True and all(type(health.get(k))is type(v)and health[k]==v for k,v in expected.items())
        except (OSError,ValueError,TypeError,KeyError,httpx.HTTPError):return False
    if profile['controller_key']=='ltx25':
        import httpx
        from services.workers.media.native import conditioned_ltx_profile as ltx
        try:
            cfg,secret=ltx_configuration(operator_settings())
            with httpx.Client(timeout=.75,trust_env=False,follow_redirects=False,transport=transport)as client:
                response=client.get(cfg['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret})
            health=response.json();expected={('adapter_digest'if key=='conditioning_adapter_digest'else key):value for key,value in profile['pins'].items()}
            return response.status_code==200 and ltx.health_matches(health,expected)
        except (OSError,ValueError,TypeError,KeyError,httpx.HTTPError):return False
    if profile['controller_key'] in {'image','image-reference','music','video','video-native720'}:
        try:
            import httpx
            key=profile['controller_key']
            if key=='video-native720':
                from services.workers.media.native import video_hd
                cfg,secret=video_hd.configuration(profile['capability_id']);endpoint=cfg['base_url']
            else:endpoint,secret=private_service(operator_settings(),key)
            with httpx.Client(timeout=.75,trust_env=False,follow_redirects=False,transport=transport)as client:
                response=client.get(endpoint+'/healthz',headers={'Authorization':'Bearer '+secret})
            health=response.json()
            if profile['capability_id']=='image-flux-klein-edit':
                from services.workers.image.registry import reference_capability
                cap=reference_capability('creator',1,health if response.status_code==200 and type(health)is dict else {})
                return cap.get('available')is True and all(cap.get(k)==v for k,v in public_pins(profile['pins']).items())
            if (response.status_code!=200 or type(health)is not dict or health.get('ready')is not True or
                health.get('qualified')is not False or health.get('capability_id')!=profile['capability_id'] or
                any(health.get(k)!=v for k,v in profile['pins'].items())):return False
            if key=='video-native720':
                return (health.get('resident_model_loads')==0 and health.get('max_duration_seconds')==5 and health.get('max_execution_seconds')==video_hd.profile(profile['capability_id'])['execution_seconds']
                        and health.get('resource_pool_id')=='gpu-media'and all(health.get(k)==v for k,v in video_hd.geometry(profile['capability_id']).items()))
            return True
        except (OSError,ValueError,TypeError,KeyError,httpx.HTTPError):return False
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
    if any(cap.get(k)!=v for k,v in public_pins(profile['pins']).items()):fail(503,'release_retired','The selected model identity changed. Refresh models before creating.')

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
    if conn.execute("SELECT count(*) n FROM model_preparations WHERE workspace_id=%s AND created_at>now()-interval '1 hour'",(workspace['id'],)).fetchone()['n']>=requests_per_hour():fail(429,'model_preparation_rate_limited','The model preparation limit was reached. Try later.',retry_after_seconds=300)
    values=(uid('prepare'),workspace['id'],user['user_id'],key,request_hash,body['capability_id'],profile['profile_id'],profile_device(profile),inventory_sha,jsonb(profile))
    if body['capability_id']in STORY_CAPABILITIES:
        row=conn.execute("INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued',now()+interval '30 minutes') RETURNING *",values).fetchone()
    else:
        row=conn.execute("INSERT INTO model_preparations(id,workspace_id,user_id,idempotency_key,request_hash,capability_id,profile_id,physical_device,inventory_sha256,profile,state) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued') RETURNING *",values).fetchone()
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
