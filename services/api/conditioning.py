"""Authorized immutable image/master references for native conditioned jobs."""
from contextlib import ExitStack,contextmanager
from datetime import datetime
from .db import now
from .errors import fail

TARGETS={'kandinsky6-image','kandinsky6-master-audio','wan22-performer','ltx25-audio'}

def execution_target(value):
    conditioning=value.get('conditioning')
    target=conditioning.get('target') if isinstance(conditioning,dict) else None
    if not isinstance(target,str) or target not in TARGETS:
        fail(503,'capacity_unavailable','This conditioned worker has no approved execution target.')
    return target

def execution_seconds(cap):
    from services.workers.media.native.conditioned_registry import execution_seconds as expected
    target=execution_target(cap)
    try:budget=expected(target)
    except ValueError:fail(503,'capacity_unavailable','This conditioned worker has no approved execution budget.')
    declared=cap.get('limits',{}).get('max_execution_seconds')
    # Accepted image jobs before this additive field retain the old600s policy.
    if declared is None and target=='kandinsky6-image':return budget
    if type(declared)is not int or declared!=budget:
        fail(503,'capacity_unavailable','This conditioned worker has no matching execution budget.')
    return budget

def accepted_execution_seconds(quote):
    target=execution_target(quote)
    value=quote.get('limits',{}).get('max_execution_seconds',600)
    allowed={600,3000} if target=='wan22-performer' else {3000} if target=='ltx25-audio' else {600}
    if type(value)is not int or value not in allowed:fail(503,'capacity_unavailable','The recorded execution budget is invalid.')
    return value

def resolve(conn,workspace,project_id,inputs,cap):
    from services.workers.media.native.conditioned_protocol import validate_inputs,settings,MAX_ASSET
    from services.workers.media.native.validation import MediaError
    if inputs.get('asset_ids') or inputs.get('lyrics') or inputs.get('style'):
        fail(422,'unsupported_conditioning','Select the explicit reference image and master audio fields for this model.')
    refs={}
    for role,key in [('reference','reference_asset_id'),('master','master_asset_id')]:
        ident=inputs.get(key)
        if ident is None:continue
        row=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",(ident,workspace,project_id)).fetchone()
        if not row:fail(422,'asset_not_ready','An accepted conditioning source is unavailable or is still being checked.')
        from .assets import assert_safe
        assert_safe(conn,row)
        meta=row['metadata'].get('manifest',row['metadata'])
        if row['size_bytes']>MAX_ASSET:fail(422,'input_limit_exceeded','Conditioning sources must be at most20MiB.')
        if role=='reference':
            width=meta.get('width',0);height=meta.get('height',0)
            if row['mime_type'] not in {'image/png','image/jpeg'} or not 32<=width<=2048 or not 32<=height<=2048:
                fail(422,'unsupported_conditioning','Select a validated PNG or JPEG between32and2048pixels on each side.')
            limits=cap.get('limits',{})
            exact_width=limits.get('reference_exact_width');exact_height=limits.get('reference_exact_height')
            if (exact_width is not None and width!=exact_width) or (exact_height is not None and height!=exact_height):
                fail(422,'unsupported_conditioning',f'This model requires a reference image exactly {exact_width} × {exact_height} pixels.')
        else:
            probe=meta.get('probe',{});duration=meta.get('duration_ms') or round(float(probe.get('format',{}).get('duration',0))*1000);offset=inputs.get('master_offset_ms') or 0
            audio=next((s for s in probe.get('streams',[]) if s.get('codec_type')=='audio'),meta)
            if row['mime_type']!='audio/wav' or audio.get('codec_name',audio.get('codec'))!='pcm_s16le' or str(audio.get('sample_rate')) not in {'24000','44100','48000'} or audio.get('channels') not in {1,2} or not 5000<=duration<=120000 or offset+5000>duration:
                fail(422,'unsupported_conditioning','Select a validated PCM16 WAV master at24/44.1/48kHz, mono/stereo, with a complete five-second excerpt within120seconds.')
        refs[role]={'asset_id':row['id'],'workspace_id':workspace,'project_id':project_id,'sha256':row['checksum'],'mime_type':row['mime_type'],'size_bytes':row['size_bytes'],'expires_at':row['expires_at'].isoformat()}
    refs.update(master_offset_ms=inputs.get('master_offset_ms') or 0,duration_ms=5000)
    try:
        validate_inputs(cap['conditioning']['target'],refs,workspace_id=workspace,reference_asset_id=inputs.get('reference_asset_id'),master_asset_id=inputs.get('master_asset_id'),master_offset_ms=inputs.get('master_offset_ms') or 0,performer_consent=inputs.get('performer_consent'))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    return refs

def validate_quote(conn,workspace,body,cap):
    execution_seconds(cap)
    from services.workers.media.native.conditioned_protocol import settings
    from services.workers.media.native.validation import MediaError
    try:settings(cap['conditioning']['target'],body['input']['prompt'],body.get('parameters',{}))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    return resolve(conn,workspace,body['project_id'],body['input'],cap)

def validate_accepted(conn,q):
    current=resolve(conn,q['workspace_id'],q['project_id'],q['input'],q)
    if current!=q.get('conditioning_refs'):
        fail(409,'conditioning_changed','An accepted conditioning source changed or expired. Request a fresh quote.')
    return current

def source_expiry(q):
    return min(datetime.fromisoformat(ref['expires_at']) for role,ref in q['conditioning_refs'].items() if role in {'reference','master'})

@contextmanager
def local_sources(q):
    from . import assets
    from .db import transaction
    from services.workers.media.native.conditioned import LocalAsset
    with ExitStack() as stack:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(q['workspace_id'],))
            validate_accepted(conn,q)
            rows={role:conn.execute('SELECT * FROM assets WHERE id=%s',(ref['asset_id'],)).fetchone() for role,ref in q['conditioning_refs'].items() if role in {'reference','master'}}
        result={}
        for role,row in rows.items():
            path=stack.enter_context(assets.plaintext(row))
            result[role]=LocalAsset(row['id'],row['workspace_id'],path,row['mime_type'],row['checksum'])
        yield result
