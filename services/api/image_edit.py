"""Scoped immutable reference binding for the explicit local FLUX edit route.

The original asset stays unchanged. These guards make source identity and expiry
part of admission, dispatch and publication, including held-output recovery.
"""
from contextlib import contextmanager
from datetime import datetime
import re

from fastapi import HTTPException
from .db import now
from .errors import fail

CAPABILITY='image-flux-klein-edit'
TARGET='flux2-klein-reference'
RELEASE='flux2-klein-e7b7dc27-d037-reference-v1'
REF_FIELDS={'asset_id','workspace_id','project_id','sha256','mime_type','size_bytes','width','height','expires_at'}
MAX_BYTES=20*1024*1024


def selected(value):
    return isinstance(value,dict) and value.get('capability_id',value.get('id'))==CAPABILITY


def _profile(value):
    from services.workers.image.registry import MODELS
    from services.workers.image.reference import source_digest
    model=MODELS['image-flux-klein'];policy=value.get('conditioning')
    if (not selected(value) or value.get('mode')!='image' or value.get('route')!='native-diffusers-image'
            or value.get('environment_profile')!='gpu-staging' or value.get('model_id')!=model['model_id'] or value.get('release_id')!=RELEASE
            or value.get('checkpoint_digest')!=model['checkpoint_digest']
            or value.get('checkpoint_revision')!=model['revision']
            or not re.fullmatch(r'sha256:[a-f0-9]{64}',str(value.get('runtime_image_digest','')))
            or not re.fullmatch(r'[a-f0-9]{64}',str(value.get('conditioning_adapter_digest','')))
            or value.get('conditioning_adapter_digest')!=source_digest()
            or not isinstance(policy,dict) or policy.get('target')!=TARGET
            or policy.get('reference_image')!='required' or policy.get('master_audio')!='unsupported'
            or policy.get('model_conditions_on_audio') is not False
            or policy.get('performer_consent_required') is not False
            or policy.get('adapter_digest')!=value.get('conditioning_adapter_digest')):
        fail(409,'image_edit_profile_changed','The accepted reference-edit profile is unavailable. Choose the current model and create again.')


def _source(conn,workspace,project_id,ident):
    if not isinstance(ident,str) or not ident or len(ident)>160:
        fail(422,'unsupported_conditioning','Choose one validated PNG or JPEG reference from this project.')
    row=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",
                     (ident,workspace,project_id)).fetchone()
    if not row:fail(422,'asset_not_ready','The reference is unavailable in this project or is still being checked.')
    from .assets import assert_safe
    assert_safe(conn,row)
    metadata=_metadata(row);width=metadata.get('width');height=metadata.get('height')
    if (row['mime_type'] not in {'image/png','image/jpeg'} or type(row['size_bytes'])is not int
            or not 1<=row['size_bytes']<=MAX_BYTES
            or not isinstance(row['checksum'],str) or not re.fullmatch(r'[a-f0-9]{64}',row['checksum'])
            or type(width)is not int or type(height)is not int or not 32<=width<=1024 or not 32<=height<=1024
            or width%32 or height%32 or width*height>1048576):
        fail(422,'unsupported_conditioning','Use a validated PNG or JPEG up to 20 MiB, 32–1024 pixels per side in multiples of 32, and at most 1,048,576 pixels.')
    return row


def _metadata(row):
    from .reference_copy import POLICIES
    metadata=row['metadata'];manifest=metadata.get('manifest')
    # Canonical upload copies have a lineage-only manifest. Their dimensions
    # come from the isolated full decode, after live source checks in _source.
    return metadata if isinstance(manifest,dict) and manifest.get('purpose') in POLICIES else manifest or metadata


def resolve(conn,workspace,project_id,inputs,cap):
    _profile(cap)
    if (not isinstance(inputs,dict) or set(inputs)-{'prompt','asset_ids','reference_asset_id'}
            or type(inputs.get('asset_ids',[]))is not list or inputs.get('asset_ids')):
        fail(422,'unsupported_conditioning','Choose the explicit reference-image field without other files, audio or performer inputs.')
    row=_source(conn,workspace,project_id,inputs.get('reference_asset_id'))
    metadata=_metadata(row)
    return {'reference':{'asset_id':row['id'],'workspace_id':workspace,'project_id':project_id,
                         'sha256':row['checksum'],'mime_type':row['mime_type'],'size_bytes':row['size_bytes'],
                         'width':metadata['width'],'height':metadata['height'],'expires_at':row['expires_at'].isoformat()}}


def validate_quote(conn,workspace,body,cap):
    _profile(cap);inputs=body.get('input');prompt=inputs.get('prompt')if isinstance(inputs,dict)else None
    if not isinstance(prompt,str)or not prompt.strip()or '\x00'in prompt:
        fail(422,'invalid_input','Enter an edit instruction and choose one reference image.')
    try:prompt_bytes=len(prompt.encode('utf-8'))
    except UnicodeError:fail(422,'invalid_input','Enter an edit instruction using valid UTF-8 text.')
    if prompt_bytes>7872:fail(422,'input_limit_exceeded','The edit instruction exceeds this image profile’s text limit.')
    from services.workers.image.validation import settings,ImageError
    from services.workers.image.registry import MODELS
    try:settings(body.get('parameters',{}),MODELS['image-flux-klein'])
    except ImageError as error:fail(422,error.code.lower(),str(error))
    return resolve(conn,workspace,body['project_id'],inputs,cap)


def validate_accepted(conn,q):
    try:current=resolve(conn,q['workspace_id'],q['project_id'],q['input'],q)
    except HTTPException as error:
        if error.status_code in {404,410,422}:
            fail(409,'image_reference_changed','The accepted reference changed, expired or became unavailable. Create again with an accepted source.')
        raise
    if current!=q.get('conditioning_refs'):
        fail(409,'image_reference_changed','The accepted reference metadata changed. Request a fresh quote.')
    return current


def source_expiry(q):
    refs=q.get('conditioning_refs');ref=refs.get('reference')if isinstance(refs,dict)else None
    if not isinstance(refs,dict)or set(refs)!={'reference'}or not isinstance(ref,dict)or set(ref)!=REF_FIELDS:
        fail(409,'image_reference_changed','The accepted reference binding is unavailable.')
    try:expiry=datetime.fromisoformat(ref['expires_at'].replace('Z','+00:00'))
    except (ValueError,TypeError,AttributeError):fail(409,'image_reference_changed','The accepted reference expiry is invalid.')
    if expiry.tzinfo is None:fail(409,'image_reference_changed','The accepted reference expiry requires a timezone.')
    return expiry


@contextmanager
def local_reference(q):
    from . import assets
    from .db import transaction
    from services.workers.media.native.conditioned import LocalAsset
    with transaction()as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(q['workspace_id'],))
        validate_accepted(conn,q)
        row=_source(conn,q['workspace_id'],q['project_id'],q['input']['reference_asset_id'])
    with assets.plaintext(row)as path:
        yield LocalAsset(row['id'],row['workspace_id'],path,row['mime_type'],row['checksum'])


def validate_output_binding(q,metadata):
    """Check the original native source/pin receipt before any publish or debit."""
    _profile(q);source_expiry(q);ref=q['conditioning_refs']['reference']
    expected={'capability_id':CAPABILITY,'conditioning_target':TARGET,'model_id':q['model_id'],'release_id':q['release_id'],
              'checkpoint_digest':q['checkpoint_digest'],'upstream_revision':q['checkpoint_revision'],'runtime_image_digest':q['runtime_image_digest'],
              'conditioning_adapter_digest':q['conditioning_adapter_digest'],'reference_asset_id':ref['asset_id'],
              'reference_source_sha256':ref['sha256'],'reference_width':ref['width'],'reference_height':ref['height'],
              'source_assets':[{'asset_id':ref['asset_id'],'sha256':ref['sha256'],'role':'reference'}]}
    if (not isinstance(metadata,dict)or any(metadata.get(k)!=v for k,v in expected.items())
            or metadata.get('synthetic')is not False or metadata.get('environment_profile')!='gpu-staging'
            or metadata.get('qualified')is not False or metadata.get('input_training_included')is not False or metadata.get('mime_type')!='image/png'):
        fail(409,'image_edit_result_invalid','The reference-edit result does not match the accepted source and model.')


def validate_publication(conn,q,metadata):
    validate_accepted(conn,q);validate_output_binding(q,metadata)
    try:expiry=datetime.fromisoformat(metadata['expires_at'].replace('Z','+00:00'))
    except (KeyError,ValueError,TypeError,AttributeError):fail(409,'image_edit_result_invalid','The edited output requires a bounded source expiry.')
    if expiry.tzinfo is None or expiry<=now() or expiry>source_expiry(q):
        fail(409,'image_edit_result_invalid','The edited output cannot outlive its accepted reference.')


def validate_result_publication(conn,q,result):
    manifests=result.get('assets')if isinstance(result,dict)else None
    if not isinstance(manifests,list)or len(manifests)!=1:
        fail(409,'image_edit_result_invalid','Exactly one original reference-edit output is required.')
    validate_publication(conn,q,manifests[0])
