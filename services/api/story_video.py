"""Immutable optional sources for the two native prompt-video releases.

Quote, admission, dispatch and both publication boundaries share this policy.
Plain prompts carry an explicit duration receipt even when no sources exist.
"""
from contextlib import ExitStack,contextmanager
from datetime import datetime,timedelta
import hashlib,io,re,wave
from fastapi import HTTPException
from PIL import Image
from .db import now
from .errors import fail
from services.workers.media.native import story_video_spec as spec
from services.workers.media.native.validation import MediaError


def selected(value):return type(value)is dict and value.get('route')==spec.ROUTE


def identity(value):
    ident=value.get('capability_id',value.get('id'))
    if ident not in spec.PROFILES:fail(503,'story_video_unavailable','Choose an exact native video release.')
    return ident


def accepted_execution_seconds(value):
    if value.get('limits',{}).get('max_execution_seconds')!=spec.MAX_EXECUTION_SECONDS or type(value['limits']['max_execution_seconds'])is not int:
        fail(503,'capacity_unavailable','The accepted native video execution budget changed.')
    return spec.MAX_EXECUTION_SECONDS


def assert_current(value):
    ident=identity(value)
    try:p=spec.profile(ident);cfg,_=spec.configuration(ident)
    except (MediaError,OSError,ValueError,KeyError):fail(503,'story_video_unavailable','The pinned native video configuration is unavailable.')
    expected={'route':spec.ROUTE,'mode':'video','environment_profile':'gpu-staging','model_id':p['model_id'],
      'release_id':p['release_id'],'upstream_revision':p['revision'],'checkpoint_revision':p['revision'],'checkpoint_digest':p['checkpoint_digest'],'runtime_image_digest':cfg['runtime_image_digest'],
      'resource_pool_id':'gpu-media','adapter_digest':cfg['adapter_digest'],'conditioning_adapter_digest':cfg['adapter_digest']}
    policy={'target':p['target'],'reference_image':'optional','master_audio':'optional','performer_consent_required':False,'model_conditions_on_audio':p['engine']=='ltx'}
    if any(type(value.get(k))is not type(v)or value[k]!=v for k,v in expected.items())or value.get('conditioning')!=policy:
        fail(409,'release_withdrawn','The accepted video release or source policy changed. Request a fresh quote.')
    accepted_execution_seconds(value)
    limits=value.get('limits',{})
    default=spec.FORMATS[spec.DEFAULT_FORMAT]
    required={'min_duration_seconds':1,'max_duration_seconds':30,'max_output_bytes':spec.MAX_BYTES,'width':default['width'],'height':default['height'],'frame_rate':spec.FPS,
              'output_formats':spec.output_formats(),'output_formats_sha256':spec.formats_digest(),
              'master_clip_duration_parameter':'duration_seconds','master_max_duration_seconds':120,'master_max_offset_ms':120000}
    if any(type(limits.get(k))is not type(v)or limits[k]!=v for k,v in required.items()):
        fail(409,'release_withdrawn','The accepted native video limits changed. Request a fresh quote.')
    if value.get('max_credits',value.get('price_credits'))!=spec.PRICE_CREDITS:
        fail(409,'release_withdrawn','The native engineering video price changed. Request a fresh quote.')
    return p


def _source_bytes(row,role,duration_ms,offset):
    from . import assets
    try:
        with assets.plaintext(row)as path:
            with path.open('rb')as stream:raw=stream.read(spec.MAX_SOURCE_BYTES+1)
        if len(raw)!=row['size_bytes']or hashlib.sha256(raw).hexdigest()!=row['checksum']:
            raise ValueError('source_integrity')
        if role=='reference':
            with Image.open(io.BytesIO(raw))as image:
                width,height=image.size
                if image.format not in{'PNG','JPEG'}or row['mime_type']!={'PNG':'image/png','JPEG':'image/jpeg'}[image.format]or getattr(image,'n_frames',1)!=1 or not 32<=width<=2048 or not 32<=height<=2048:
                    raise ValueError('source_image')
                image.verify()
            with Image.open(io.BytesIO(raw))as image:image.load()
        else:
            with wave.open(io.BytesIO(raw),'rb')as audio:
                frames,rate,channels,width=audio.getnframes(),audio.getframerate(),audio.getnchannels(),audio.getsampwidth()
                if row['mime_type']!='audio/wav'or audio.getcomptype()!='NONE'or width!=2 or rate not in{24000,44100,48000}or channels not in{1,2}or not 0<frames<=120*rate or (offset+duration_ms)*rate>frames*1000:
                    raise ValueError('source_audio')
                if len(audio.readframes(frames+1))!=frames*channels*width:raise ValueError('source_audio_truncated')
    except (OSError,ValueError,EOFError,wave.Error,Image.DecompressionBombError):
        fail(422,'unsupported_conditioning','Choose an intact PNG/JPEG between32and2048pixels, or a PCM16 WAV at24/44.1/48kHz mono/stereo containing the complete selected excerpt within120seconds.')


def resolve(conn,workspace,project_id,inputs,value):
    ident=identity(value)
    if type(inputs)is not dict:fail(422,'unsupported_conditioning','Choose a prompt and optional explicit sources.')
    try:parameters=spec.settings(ident,inputs.get('prompt'),value.get('parameters',{}))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    if set(inputs)-{'prompt','asset_ids','reference_asset_id','master_asset_id','master_offset_ms'}or 'asset_ids'in inputs and(type(inputs['asset_ids'])is not list or inputs['asset_ids']):
        fail(422,'unsupported_conditioning','Use the prompt and optional explicit image/master fields only.')
    offset=inputs.get('master_offset_ms',0)
    if type(offset)is not int or not 0<=offset<=120000 or offset and not inputs.get('master_asset_id'):
        fail(422,'unsupported_conditioning','Choose a valid source offset with an accepted master WAV.')
    duration_ms=parameters['duration_seconds']*1000
    refs={'master_offset_ms':offset,'duration_ms':duration_ms}
    from .assets import assert_safe
    for role,key in [('reference','reference_asset_id'),('master','master_asset_id')]:
        source=inputs.get(key)
        if source is None:continue
        if not isinstance(source,str)or not source or len(source)>160:fail(422,'asset_not_ready','Choose an accepted source from this project.')
        row=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",(source,workspace,project_id)).fetchone()
        if not row:fail(422,'asset_not_ready','The selected source is unavailable in this project or is still being checked.')
        assert_safe(conn,row)
        if type(row['size_bytes'])is not int or not 0<row['size_bytes']<=spec.MAX_SOURCE_BYTES or not re.fullmatch('[a-f0-9]{64}',str(row['checksum'])):
            fail(422,'input_limit_exceeded','Choose an intact conditioning source of at most20MiB.')
        _source_bytes(row,role,duration_ms,offset)
        refs[role]={'asset_id':row['id'],'workspace_id':workspace,'project_id':project_id,'sha256':row['checksum'],'mime_type':row['mime_type'],'size_bytes':row['size_bytes'],'expires_at':row['expires_at'].isoformat()}
    return refs


def validate_quote(conn,workspace,body,cap):
    assert_current(cap)
    try:spec.require_format(body.get('parameters',{}))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    return resolve(conn,workspace,body['project_id'],body['input'],{**cap,'parameters':body.get('parameters',{})})


def validate_accepted(conn,value):
    assert_current(value)
    try:current=resolve(conn,value['workspace_id'],value['project_id'],value['input'],value)
    except HTTPException as error:
        if error.status_code in{403,404,410,422}:fail(409,'conditioning_changed','An accepted video source changed, expired or was withdrawn. Request a fresh quote.')
        raise
    if current!=value.get('conditioning_refs'):
        fail(409,'conditioning_changed','The accepted video source receipt changed. Request a fresh quote.')
    return current


def source_expiry(value):
    return min([now()+timedelta(days=value['retention_days'])]+[datetime.fromisoformat(ref['expires_at'])for role,ref in value['conditioning_refs'].items()if role in{'reference','master'}])


def validate_publication(conn,value,manifest):
    validate_accepted(conn,value)
    p=spec.profile(identity(value));parameters=spec.settings(identity(value),value['input']['prompt'],value['parameters'])
    expected={'capability_id':identity(value),'target':p['target'],'model_id':value['model_id'],'release_id':value['release_id'],
              'checkpoint_digest':value['checkpoint_digest'],'runtime_image_digest':value['runtime_image_digest'],'adapter_digest':value['adapter_digest'],
              'duration_ms':parameters['duration_seconds']*1000,'width':parameters['width'],'height':parameters['height'],'frame_rate':24,
              'frame_count':parameters['duration_seconds']*24,'native_execution_verified':True,'native_process_drained':True,
              'synthetic':False,'original_sources_unchanged':True,'conditioning_refs':value['conditioning_refs']}
    if 'resolution'in parameters:
        expected.update(spec.geometry(identity(value),parameters))
        expected['output_geometry_policy']='native-64-grid-center-crop-no-rescale'
    sources=[{'role':role,**{k:value['conditioning_refs'][role][k]for k in('asset_id','workspace_id','mime_type','sha256','size_bytes')}}for role in('reference','master')if role in value['conditioning_refs']]
    expected['source_assets']=sources
    if any(type(manifest.get(k))is not type(v)or manifest[k]!=v for k,v in expected.items()):
        fail(409,'story_result_binding','The video result does not match its accepted duration, sources and native release.')
    if type(manifest.get('size_bytes'))is not int or not 0<manifest['size_bytes']<=spec.MAX_BYTES or not re.fullmatch('[a-f0-9]{64}',str(manifest.get('sha256'))):
        fail(409,'story_result_binding','The native video artifact has invalid integrity metadata.')
    return manifest


def validate_result(conn,value,result):
    if type(result)is not dict or type(result.get('assets'))is not list or len(result['assets'])!=1:
        fail(409,'story_result_binding','A complete native video artifact is required before settlement.')
    validate_publication(conn,value,result['assets'][0])


@contextmanager
def local_sources(value):
    from . import assets
    from .db import transaction
    from services.workers.media.native.conditioned import LocalAsset
    with ExitStack()as stack:
        with transaction()as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(value['workspace_id'],))
            validate_accepted(conn,value)
            rows={role:conn.execute('SELECT * FROM assets WHERE id=%s',(ref['asset_id'],)).fetchone()for role,ref in value['conditioning_refs'].items()if role in{'reference','master'}}
        local={role:LocalAsset(row['id'],row['workspace_id'],stack.enter_context(assets.plaintext(row)),row['mime_type'],row['checksum'])for role,row in rows.items()}
        yield local
