"""One immutable FLUX reference; bytes are transient and never a public URL."""
from __future__ import annotations
from datetime import datetime, timezone
from dataclasses import dataclass
import base64, hashlib, json, os, re, stat
from pathlib import Path
from .validation import ImageError

CAPABILITY='image-flux-klein-edit'
RELEASE='flux2-klein-e7b7dc27-d037-reference-v1'
TARGET='flux2-klein-reference'
MAX_BYTES=20*1024*1024
MAX_PIXELS=1024*1024
FIELDS={'asset_id','workspace_id','project_id','sha256','mime_type','size_bytes','width','height','expires_at'}
SOURCE_FILES=('adapter.py','client.py','server.py','registry.py','validation.py','reference.py','device.py')

@dataclass(frozen=True)
class TransportReference:
    asset_id:str
    workspace_id:str
    path:Path
    mime_type:str
    sha256:str

def source_digest():
    here=Path(__file__).resolve().parent
    files={name:hashlib.sha256((here/name).read_bytes()).hexdigest()for name in SOURCE_FILES}
    files['../gpu_device.py']=hashlib.sha256((here.parent/'gpu_device.py').read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def live(ref):
    try:
        expiry=datetime.fromisoformat(ref['expires_at'].replace('Z','+00:00'))
        if expiry.tzinfo is None or expiry<=datetime.now(timezone.utc):raise ValueError()
    except (KeyError,TypeError,ValueError,AttributeError):
        raise ImageError('REFERENCE_EXPIRED','The accepted reference is expired or lacks an aware expiry.')from None

def validate_refs(refs,workspace_id):
    if not isinstance(refs,dict)or set(refs)!={'reference'}:
        raise ImageError('REFERENCE_REQUIRED','Exactly one frozen reference image is required.')
    ref=refs['reference']
    if not isinstance(ref,dict)or set(ref)!=FIELDS:
        raise ImageError('REFERENCE_SCOPE','The immutable reference fields differ from the accepted source.')
    if any(not isinstance(ref[k],str)or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',ref[k])for k in('asset_id','workspace_id','project_id'))or ref['workspace_id']!=workspace_id:
        raise ImageError('REFERENCE_SCOPE','The reference must belong to the admitted workspace and project.')
    if not isinstance(ref['sha256'],str)or not re.fullmatch('[a-f0-9]{64}',ref['sha256']):
        raise ImageError('REFERENCE_INTEGRITY','A frozen reference checksum is required.')
    if not isinstance(ref['mime_type'],str)or ref['mime_type']not in{'image/png','image/jpeg'}or type(ref['size_bytes'])is not int or not 0<ref['size_bytes']<=MAX_BYTES:
        raise ImageError('REFERENCE_LIMIT','Select one bounded PNG or JPEG reference.')
    if any(type(ref[k])is not int or not 32<=ref[k]<=1024 or ref[k]%32 for k in('width','height'))or ref['width']*ref['height']>MAX_PIXELS:
        raise ImageError('REFERENCE_DIMENSIONS','Reference dimensions must be multiples of 32 from 32 to 1024, within one megapixel.')
    live(ref)
    return ref

def check_bytes(raw,ref):
    if not isinstance(raw,bytes)or len(raw)!=ref['size_bytes']or len(raw)>MAX_BYTES or hashlib.sha256(raw).hexdigest()!=ref['sha256']:
        raise ImageError('REFERENCE_INTEGRITY','Reference bytes differ from the accepted source.')
    if ref['mime_type']=='image/png'and not raw.startswith(b'\x89PNG\r\n\x1a\n')or ref['mime_type']=='image/jpeg'and not raw.startswith(b'\xff\xd8\xff'):
        raise ImageError('REFERENCE_MIME','Reference signature differs from the declared PNG/JPEG type.')
    return raw

def local_bytes(reference,refs,workspace_id):
    ref=validate_refs(refs,workspace_id)
    if reference is None or any(getattr(reference,key,None)!=ref[key]for key in('asset_id','workspace_id','mime_type','sha256'))or not isinstance(getattr(reference,'path',None),(str,Path)):
        raise ImageError('REFERENCE_SCOPE','The local source differs from its immutable reference handle.')
    path=Path(reference.path)
    if not path.is_absolute()or path.is_symlink():
        raise ImageError('REFERENCE_PATH','A canonical private source file is required.')
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb')as source:
            metadata=os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode)or metadata.st_uid!=os.getuid()or metadata.st_size!=ref['size_bytes']:
                raise ImageError('REFERENCE_INTEGRITY','The private source file changed before dispatch.')
            raw=source.read(MAX_BYTES+1)
    except OSError:
        raise ImageError('REFERENCE_PATH','The admitted private source is unavailable.')from None
    return check_bytes(raw,ref)

def decode_payload(encoded,refs,workspace_id):
    ref=validate_refs(refs,workspace_id)
    if not isinstance(encoded,str)or len(encoded)>MAX_BYTES*4//3+8:
        raise ImageError('REFERENCE_LIMIT','The private reference transfer exceeds its bound.')
    try:raw=base64.b64decode(encoded,validate=True)
    except (ValueError,UnicodeError):raise ImageError('REFERENCE_INTEGRITY','The private reference encoding is invalid.')from None
    return check_bytes(raw,ref)

def pixels(reference,refs,workspace_id):
    """Full local decode; no spatial transformation or original-byte mutation."""
    from PIL import Image,UnidentifiedImageError
    import io,warnings
    ref=validate_refs(refs,workspace_id);raw=local_bytes(reference,refs,workspace_id)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw))as image:
                if image.format!=('PNG'if ref['mime_type']=='image/png'else'JPEG')or image.size!=(ref['width'],ref['height'])or getattr(image,'n_frames',1)!=1:
                    raise ImageError('REFERENCE_DIMENSIONS','Decoded reference dimensions, type or frame count changed.')
                image.load();result=image.convert('RGB').copy()
    except ImageError:raise
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombWarning,Image.DecompressionBombError):
        raise ImageError('REFERENCE_DECODE','The bounded reference did not decode completely.')from None
    return result

def profile(health):
    return {'ready':health['ready'],'capability_id':CAPABILITY,'target':TARGET,'model_id':health['model_id'],
        'release_id':RELEASE,'upstream_revision':health['upstream_revision'],'checkpoint_digest':health['checkpoint_digest'],
        'runtime_image_digest':health['runtime_image_digest'],'conditioning_adapter_digest':source_digest(),
        'max_reference_images':1,'max_reference_bytes':MAX_BYTES,'max_reference_image_pixels':MAX_PIXELS,
        'min_reference_dimension':32,'max_reference_width':1024,'max_reference_height':1024,'reference_dimension_multiple':32,
        'reference_mime_types':['image/png','image/jpeg'],'reference_processing':'RGB conversion; no spatial resize or crop',
        'qualified':False}

def manifest(ref):
    return {'capability_id':CAPABILITY,'conditioning_target':TARGET,'conditioning_adapter_digest':source_digest(),
        'reference_asset_id':ref['asset_id'],'reference_source_sha256':ref['sha256'],
        'reference_width':ref['width'],'reference_height':ref['height'],'reference_expires_at':ref['expires_at'],
        'reference_processing':'RGB conversion; no spatial resize or crop','input_training_included':False,
        'source_assets':[{'asset_id':ref['asset_id'],'sha256':ref['sha256'],'role':'reference'}]}
