"""Fixed historical source closure, exposed through verification helpers only.

Archives stay byte exact. New files in today's source glob do not rewrite the
old closure, while any changed or missing old source file fails verification.
"""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

HOSTS = {'bddb2d870632396213d36df522c6dc64ddfe90e9553370a4a9274d6b64e546e4',
    'de44e0b4d19db7a4eba65a18543726d338cfc3b405412b3d78589f7c436cfdde'}
CLOSURE = '11ba6da739ea0f57c42d5c3a1b2e887fdd361e263426e3ffe2f62a4332fecfa5'
EXECUTOR = '9c0e51d5d86f158cab8d72e3597f8bd241d161e8f7421fbc8eeaaf69aa74c062'
ENGINE = '20a3ce8598c28a222d20c0af6395f4049cf3ecab1de1061290b6ee200e68d0c4'
IMAGE = 'sha256:3c5c7d9b8e28fd489c6bf988567fcee01c0467bcb1106ad482293b8e1aa3fc90'
RECIPE = 'e47a5be395225a203729a36d449d17a104f407f0a831cde8a07cfb4a961efdd9'
HELPERS = {'SCHEMA','PROFILE_FIELDS','ID','SHA','ADAPTER_FILENAME','_raw','_json','_sha',
    '_canonical','_verified_signature','_verify_result','_bytes','authenticated_telemetry'}


def require(value, code):
    if not value:
        raise ValueError(code)


def _sources(current, value):
    sources = value['source_sha256']
    require(type(sources) is dict and current.spec.digest(sources) == CLOSURE,
        'CAMPAIGN_HISTORICAL_CLOSURE')
    infrastructure = {'infra/gpu/ltx_campaign_probe.py','infra/gpu/ltx_probe_inputs.py'}
    require(infrastructure <= set(sources)
        and current.spec.digest({name:sha for name,sha in sources.items() if name not in infrastructure}) == EXECUTOR
        and value['executor_digest'] == EXECUTOR and value['engine_digest'] == ENGINE
        and sources.get('ml/ltx_lab/campaign_engine.py') == ENGINE, 'CAMPAIGN_HISTORICAL_EXECUTOR')
    for name, checksum in sources.items():
        relative = Path(name)
        require(type(name) is str and not relative.is_absolute() and '..' not in relative.parts
            and current.SHA.fullmatch(str(checksum)), 'CAMPAIGN_HISTORICAL_SOURCE_PATH')
        path = current.spec.ROOT / relative
        require(path.resolve() == path and path.is_file() and current.spec.file_sha(path) == checksum,
            'CAMPAIGN_HISTORICAL_SOURCE_CHANGED')


def load_profile(path, archive, current):
    path = Path(path); raw = current._raw(path); value = json.loads(raw)
    source = current.spec.file_sha(archive.__file__)
    require(source in HOSTS and type(value) is dict and set(value) == archive.PROFILE_FIELDS
        and value['schema_version'] == archive.SCHEMA + '-profile'
        and value['host_source_sha256'] == source, 'CAMPAIGN_HISTORICAL_PROFILE')
    current.probe.device_custody({'device':value['device'],'gpu_uuid':value['gpu_uuid']})
    for key in ['dataset_digest','ffmpeg_sha256','image_record_sha256','host_source_sha256',
            'executor_digest','engine_digest','public_key_sha256','import_id']:
        require(type(value[key]) is str and current.SHA.fullmatch(value[key]), 'CAMPAIGN_HOST_PIN')
    for key in ['deployment_root','dataset_root','weights']:
        current._canonical(value[key],directory=True)
    current._canonical(value['operation_root'],directory=True,private=True)
    for key in ['image_record','signing_public_key_file']:
        current._canonical(value[key],private=True)
    require(type(value['signing_private_key_file'])is str and Path(value['signing_private_key_file']).is_absolute(),
        'CAMPAIGN_HISTORICAL_PRIVATE_KEY_REFERENCE')
    current._canonical(value['ffmpeg'])
    for key,low,high in [('max_steps',1,2000),('max_wall_seconds',60,7200),
        ('max_output_bytes',1024**2,256*1024**3),('max_snapshot_bytes',1024**2,256*1024**3),
        ('max_agent_calls',16,16),('ffmpeg_size_bytes',1,256*1024**2)]:
        require(type(value[key]) is int and low <= value[key] <= high, 'CAMPAIGN_HOST_CAP')
    if source == current.TELEMETRY_V2_HOST_SHA256:
        require(type(value['max_pipeline_wall_seconds']) is int
            and value['max_wall_seconds'] <= value['max_pipeline_wall_seconds'] <= 18000
            and value['telemetry_source_sha256'] == current.spec.file_sha(current.telemetry.__file__),
            'CAMPAIGN_HISTORICAL_TELEMETRY_SOURCE')
    _sources(current,value)
    image_raw = current._raw(value['image_record']); image = json.loads(image_raw)
    require(hashlib.sha256(image_raw).hexdigest() == value['image_record_sha256']
        and image.get('sources') == value['source_sha256'] and image.get('executor_digest') == CLOSURE
        and image.get('engine_digest') == ENGINE and image.get('base_image') == current.probe.BASE_IMAGE
        and image.get('image_digest') == IMAGE and image.get('recipe_digest') == RECIPE
        and image.get('cpu_import_ready') is True and type(image.get('gpu_calls')) is int
        and image['gpu_calls'] == 0, 'CAMPAIGN_HISTORICAL_IMAGE')
    recipe = {key:image[key] for key in ['schema_version','base_image','sources','dockerfile_sha256']}
    require(current.spec.digest(recipe) == RECIPE, 'CAMPAIGN_HISTORICAL_IMAGE_RECIPE')
    require(current.spec.file_sha(value['ffmpeg']) == value['ffmpeg_sha256']
        and Path(value['ffmpeg']).stat().st_size == value['ffmpeg_size_bytes'], 'CAMPAIGN_HOST_FFMPEG')
    public = current._raw(value['signing_public_key_file'],32)
    require(len(public) == 32 and hashlib.sha256(public).hexdigest() == value['public_key_sha256'],
        'CAMPAIGN_HOST_KEY')
    # A read-only verifier needs no signing key and never reads private key bytes.
    return {'value':value,'path':path,'raw_sha256':hashlib.sha256(raw).hexdigest(),
        'image':image,'key':None,'public_key':public,'historical_verification_only':True}


class Verifier:
    __slots__ = ('_archive','_current')

    def __init__(self, archive, current):
        self._archive = archive; self._current = current

    @property
    def __file__(self):
        return self._archive.__file__

    @property
    def probe(self):
        return SimpleNamespace(LABEL=self._archive.probe.LABEL)

    def load_profile(self, path):
        return load_profile(path,self._archive,self._current)

    def __getattr__(self, name):
        if name not in HELPERS:
            raise AttributeError('Historical verifier exposes no native execution interface: ' + name)
        return getattr(self._archive,name)
