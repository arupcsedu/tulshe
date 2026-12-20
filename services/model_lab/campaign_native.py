"""Once-only fixed-Docker bridge for the separate campaign training runtime.

Scientific admission is owned by the API guard, not by an engineering receipt.
No import opens a dataset, initializes CUDA or contacts Docker. Operator keys
remain on the host; only the public verification key is mounted in the child.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import time
import sys
from types import ModuleType

from ml.ltx_lab import campaign, campaign_inputs, spec
from infra.gpu import ltx_campaign_probe as probe, ltx_probe_inputs
from . import campaign_telemetry as telemetry

SCHEMA = 'ltx-campaign-native-v1'
ADAPTER_FILENAME = 'adapter_model.safetensors'
CONFIG_ENV = 'TULSHE_MODEL_LAB_CAMPAIGN_RUNTIME_FILE'
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$')
SHA = re.compile(r'^[0-9a-f]{64}$')
PROFILE_FIELDS = {'schema_version','deployment_root','operation_root','dataset_root','import_id',
    'dataset_digest','weights','ffmpeg','ffmpeg_sha256','ffmpeg_size_bytes','image_record',
    'image_record_sha256','source_sha256','host_source_sha256','executor_digest','engine_digest',
    'device','gpu_uuid','signing_private_key_file','signing_public_key_file','public_key_sha256',
    'max_steps','max_wall_seconds','max_output_bytes','max_snapshot_bytes','max_agent_calls',
    'max_pipeline_wall_seconds','telemetry_source_sha256'}
LEGACY_HOST_SHA256='bddb2d870632396213d36df522c6dc64ddfe90e9553370a4a9274d6b64e546e4'
TELEMETRY_V2_HOST_SHA256='de44e0b4d19db7a4eba65a18543726d338cfc3b405412b3d78589f7c436cfdde'
HISTORICAL_VERIFIER_SHA256='54cbdcd6ec5c6abfaa17042f8d424f88ca82c0ab8eda1c0fbc986377b8e0da89'
PROSPECTIVE_SOURCES={'services/model_lab/campaign_calibration.py':'627161dd443f1de0efbbffe333a93502a0a329284504964cf5926cc295a1a5e6',
    'tools/ltx_calibration_plan.py':'2a8963fb3d3f4241f9fd5a9f19c4c9eedf16dc21f6c9aec0b70706c0971d6768'}
VERIFY_PROFILES_ENV='TULSHE_MODEL_LAB_CAMPAIGN_VERIFY_PROFILES_FILE'


class NativeUncertain(ValueError):
    """Observation/reconciliation only; never a new native submission."""
    native_terminal=False
    status_only=True


def require(value, code):
    if not value: raise ValueError(code)


def _raw(path, maximum=16*1024**2):
    from infra.gpu.ltx_resume_compare import private_bytes
    return private_bytes(Path(path), maximum=maximum)


def _json(path):
    return json.loads(_raw(path))


def _sha(path):return hashlib.sha256(_raw(path)).hexdigest()


def _fsync_directory(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def _mkdir(path):
    path.mkdir(mode=0o700)
    _fsync_directory(path.parent)


def _canonical(value, *, directory=False, private=False):
    require(type(value) is str, 'CAMPAIGN_HOST_PATH')
    path = Path(value)
    require(path.is_absolute() and path.resolve() == path
            and (path.is_dir() if directory else path.is_file()), 'CAMPAIGN_HOST_PATH')
    if private:
        row = path.stat()
        require(row.st_uid == os.getuid() and not row.st_mode & 0o077, 'CAMPAIGN_HOST_PRIVATE_PATH')
    return path


def load_profile(path):
    """Strict operator-owned profile. Its exact bytes are rechecked per effect."""
    path = Path(path); raw = _raw(path); value = json.loads(raw)
    require(type(value) is dict and set(value) == PROFILE_FIELDS
            and value['schema_version'] == SCHEMA+'-profile', 'CAMPAIGN_HOST_PROFILE')
    probe.device_custody({'device':value['device'],'gpu_uuid':value['gpu_uuid']})
    for key in ['dataset_digest','ffmpeg_sha256','image_record_sha256','host_source_sha256',
                'executor_digest','engine_digest','public_key_sha256','telemetry_source_sha256']:
        require(type(value[key]) is str and SHA.fullmatch(value[key]), 'CAMPAIGN_HOST_PIN')
    require(type(value['import_id']) is str and SHA.fullmatch(value['import_id']), 'CAMPAIGN_HOST_IMPORT')
    for key in ['deployment_root','dataset_root','weights']:
        _canonical(value[key],directory=True)
    _canonical(value['operation_root'],directory=True,private=True)
    for key in ['image_record','signing_private_key_file','signing_public_key_file']:
        _canonical(value[key],private=True)
    _canonical(value['ffmpeg'])
    for key, low, high in [('max_steps',1,2000),('max_wall_seconds',60,7200),
            ('max_output_bytes',1024**2,256*1024**3),('max_snapshot_bytes',1024**2,256*1024**3),
            ('max_agent_calls',1,16),('ffmpeg_size_bytes',1,256*1024**2)]:
        require(type(value[key]) is int and low <= value[key] <= high, 'CAMPAIGN_HOST_CAP')
    require(value['max_agent_calls']==16,'CAMPAIGN_AGENT_CAP_CONTRACT')
    require(type(value['max_pipeline_wall_seconds'])is int
            and value['max_wall_seconds']<=value['max_pipeline_wall_seconds']<=18000,
            'CAMPAIGN_PIPELINE_CAP')
    require(value['telemetry_source_sha256']==spec.file_sha(telemetry.__file__),'CAMPAIGN_TELEMETRY_SOURCE')
    require(value['host_source_sha256'] == spec.file_sha(__file__)
            and value['source_sha256'] == probe.source_files()
            and value['executor_digest'] == spec.source_digest()
            and value['engine_digest'] == spec.file_sha(spec.ROOT/'ml/ltx_lab/campaign_engine.py'),
            'CAMPAIGN_HOST_SOURCE')
    image_raw = _raw(value['image_record']); image = json.loads(image_raw)
    require(hashlib.sha256(image_raw).hexdigest() == value['image_record_sha256']
            and image.get('sources') == value['source_sha256']
            and image.get('executor_digest') == spec.digest(value['source_sha256'])
            and image.get('engine_digest') == value['engine_digest']
            and image.get('base_image') == probe.BASE_IMAGE
            and image.get('cpu_import_ready') is True and type(image.get('gpu_calls'))is int
            and image['gpu_calls'] == 0
            and re.fullmatch(r'sha256:[0-9a-f]{64}',str(image.get('image_digest'))),
            'CAMPAIGN_HOST_IMAGE')
    recipe = {key:image[key] for key in ['schema_version','base_image','sources','dockerfile_sha256']}
    require(image.get('recipe_digest') == spec.digest(recipe), 'CAMPAIGN_HOST_IMAGE')
    require(spec.file_sha(value['ffmpeg']) == value['ffmpeg_sha256']
            and Path(value['ffmpeg']).stat().st_size == value['ffmpeg_size_bytes'], 'CAMPAIGN_HOST_FFMPEG')
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = serialization.load_pem_private_key(_raw(value['signing_private_key_file'],16384),password=None)
    require(isinstance(key,Ed25519PrivateKey),'CAMPAIGN_HOST_KEY')
    public = _raw(value['signing_public_key_file'],16384)
    require(len(public) == 32 and public == key.public_key().public_bytes(
        serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        and hashlib.sha256(public).hexdigest() == value['public_key_sha256'],'CAMPAIGN_HOST_KEY')
    return {'value':value,'path':path,'raw_sha256':hashlib.sha256(raw).hexdigest(),
            'image':image,'key':key,'public_key':public}


def verification_host(profile_path):
    """Fixed version selection for read-only verification, never execution."""
    value=_json(profile_path);source=value.get('host_source_sha256')
    if source==LEGACY_HOST_SHA256:
        from . import campaign_native_v1
        require(type(campaign_native_v1)is ModuleType
            and Path(campaign_native_v1.__file__).resolve()==spec.ROOT/'services/model_lab/campaign_native_v1.py',
            'CAMPAIGN_ARCHIVED_HOST_ORIGIN')
        require(spec.file_sha(campaign_native_v1.__file__)==LEGACY_HOST_SHA256,'CAMPAIGN_ARCHIVED_HOST_CHANGED')
        return _historical_verifier(campaign_native_v1)
    if source==TELEMETRY_V2_HOST_SHA256:
        from . import campaign_native_v2
        require(type(campaign_native_v2)is ModuleType
            and Path(campaign_native_v2.__file__).resolve()==spec.ROOT/'services/model_lab/campaign_native_v2.py',
            'CAMPAIGN_ARCHIVED_HOST_ORIGIN')
        require(spec.file_sha(campaign_native_v2.__file__)==TELEMETRY_V2_HOST_SHA256,'CAMPAIGN_ARCHIVED_HOST_CHANGED')
        return _historical_verifier(campaign_native_v2)
    require(source==spec.file_sha(__file__),'CAMPAIGN_VERIFICATION_HOST_UNSUPPORTED')
    return sys.modules[__name__]


def _historical_verifier(archive):
    path=spec.ROOT/'services/model_lab/campaign_history.py'
    require(spec.file_sha(path)==HISTORICAL_VERIFIER_SHA256,'CAMPAIGN_HISTORICAL_VERIFIER_SOURCE')
    from . import campaign_history
    require(type(campaign_history)is ModuleType and Path(campaign_history.__file__).resolve()==path,
        'CAMPAIGN_HISTORICAL_VERIFIER_ORIGIN')
    return campaign_history.Verifier(archive,sys.modules[__name__])


def verification_profile(result, profile_path=None):
    """Resolve only operator-owned profile files; no HTTP-selected module/path."""
    if profile_path is not None:
        _canonical(str(profile_path),private=True)
        return Path(profile_path)
    candidates=[Path(os.environ[CONFIG_ENV])]
    registry=os.environ.get(VERIFY_PROFILES_ENV)
    if registry:
        document=_json(registry)
        require(type(document)is dict and set(document)=={'schema_version','profiles'}
                and document['schema_version']=='ltx-campaign-verification-profiles-v1'
                and type(document['profiles'])is list and len(document['profiles'])<=16,
                'CAMPAIGN_VERIFICATION_PROFILE_REGISTRY')
        seen=set()
        for item in document['profiles']:
            require(type(item)is dict and set(item)=={'path','sha256'}and SHA.fullmatch(str(item['sha256']))
                    and item['sha256']not in seen,'CAMPAIGN_VERIFICATION_PROFILE_REGISTRY')
            seen.add(item['sha256']);path=_canonical(item['path'],private=True)
            require(_sha(path)==item['sha256'],'CAMPAIGN_VERIFICATION_PROFILE_CHANGED')
            verification_host(path);candidates.append(path)
    action=result.get('native_action_id')
    require(type(action)is str and ID.fullmatch(action),'CAMPAIGN_HOST_ACTION')
    matches=[]
    for path in candidates:
        value=_json(path)
        if result.get('receipt_path')==str(Path(value['operation_root'])/action/'receipt.json'):
            verification_host(path);matches.append(path)
    require(matches and len({str(path.resolve())for path in matches})==1,'CAMPAIGN_VERIFICATION_PROFILE_UNAVAILABLE')
    return matches[0]


def authenticated_telemetry(receipt,loaded,directory):
    """Validate signed typed resources; legacy receipts remain unmeasured."""
    require(type(receipt.get('host_receipt_version'))is int and receipt['host_receipt_version']==2
            and receipt.get('host_source_sha256')==loaded['value']['host_source_sha256']
            and receipt.get('telemetry_source_sha256')==loaded['value']['telemetry_source_sha256']
            and receipt.get('resource_telemetry_sha256')==_sha(Path(directory)/'resource-telemetry.json'),
            'CAMPAIGN_RESOURCE_TELEMETRY_PROOF')
    intent_path=Path(directory)/'inputs/intent.json';intent=_json(intent_path)
    require(_sha(intent_path)==receipt['intent_sha256']
            and intent.get('host_source_sha256')==loaded['value']['host_source_sha256']
            and intent.get('telemetry_source_sha256')==loaded['value']['telemetry_source_sha256']
            and intent.get('max_pipeline_wall_seconds')==loaded['value']['max_pipeline_wall_seconds']
            and intent.get('config_digest')==receipt['config_digest'], 'CAMPAIGN_RESOURCE_INTENT_CONTRACT')
    value=_json(Path(directory)/'resource-telemetry.json')
    require(value==receipt.get('resource_telemetry'),'CAMPAIGN_RESOURCE_TELEMETRY_CHANGED')
    measured=telemetry.validate(value,intent_sha256=receipt['intent_sha256'],config_digest=receipt['config_digest'],
        profile_sha256=loaded['raw_sha256'],device=loaded['value']['device'],
        maximum_seconds=loaded['value']['max_pipeline_wall_seconds'])
    executor=receipt.get('elapsed_seconds')
    require(type(executor)in{int,float}and math.isfinite(executor)and executor>0
        and measured['allocated_gpu_seconds']>=executor and measured['pipeline_wall_seconds']>=executor,
        'CAMPAIGN_RESOURCE_EXECUTOR_INTERVAL')
    return measured


def verified_resource_measurements(result, *, profile_path=None):
    """Authenticate resource fields; legacy signatures never acquire telemetry."""
    path=verification_profile(result,profile_path);host=verification_host(path);loaded=host.load_profile(path)
    action=result.get('native_action_id');require(type(action)is str and ID.fullmatch(action),'CAMPAIGN_HOST_ACTION')
    directory=Path(loaded['value']['operation_root'])/action;receipt_path=directory/'receipt.json'
    require(result.get('receipt_path')==str(receipt_path)and result.get('receipt_sha256')==_sha(receipt_path),
        'CAMPAIGN_RESOURCE_RECEIPT_PATH')
    receipt=_verified_signature(_json(receipt_path),loaded['public_key'])
    require(all(type(result.get(key))is type(value)and result[key]==value for key,value in receipt.items())
        and receipt.get('state')=='completed'
        and all(receipt.get('custody',{}).get(key)is True for key in
            ['drain_confirmed','mutex_held_through_cuda_drain','prior_profile_restored']),
        'CAMPAIGN_RESOURCE_RECEIPT_STATE')
    if host is sys.modules[__name__]or spec.file_sha(host.__file__)==TELEMETRY_V2_HOST_SHA256:
        return host.authenticated_telemetry(receipt,loaded,directory)
    require('resource_telemetry'not in receipt and 'host_receipt_version'not in receipt,'CAMPAIGN_LEGACY_TELEMETRY_FORBIDDEN')
    return {'pipeline_wall_seconds':None,'allocated_gpu_seconds':None,
        'gpu_measurement_scope':'unmeasured_no_allocated_gpu_lease_telemetry','kernel_busy_seconds':None}


def _signed(value, key):
    return {'algorithm':'Ed25519','claims':value,
            'signature':base64.b64encode(key.sign(spec.packed(value))).decode()}


def _calibration_module():
    # Fixed reviewed modules are checked before import; profiles cannot select
    # arbitrary executable paths or declare their own validator implementation.
    require(all(spec.file_sha(spec.ROOT/name)==checksum for name,checksum in PROSPECTIVE_SOURCES.items()),
        'CAMPAIGN_PROSPECTIVE_SOURCE_CHANGED')
    from . import campaign_calibration
    def origin(module,name):
        require(type(module)is ModuleType and type(module.__dict__.get('__file__'))is str
            and Path(module.__file__).resolve()==spec.ROOT/name,'CAMPAIGN_PROSPECTIVE_MODULE_ORIGIN')
    origin(campaign_calibration,'services/model_lab/campaign_calibration.py')
    origin(campaign_calibration.planner,'tools/ltx_calibration_plan.py')
    origin(campaign_calibration.campaign_inputs,'ml/ltx_lab/campaign_inputs.py')
    return campaign_calibration


def _prospective(loaded, descriptor):
    require(type(descriptor)is dict and set(descriptor)=={'plan_path','plan_sha256','profile_sha256','case_id'}
        and type(descriptor['profile_sha256'])is str and SHA.fullmatch(descriptor['profile_sha256'])
        and descriptor['profile_sha256']==loaded['raw_sha256'],'CAMPAIGN_PROSPECTIVE_PROFILE_PIN')
    _canonical(descriptor['plan_path'],private=True)
    return _calibration_module().load_plan(loaded['value'],loaded['raw_sha256'],descriptor['plan_path'],
        expected_plan_sha256=descriptor['plan_sha256'],case_id=descriptor['case_id'])


def verify_prospective_receipt(receipt,intent,config,records,scope,loaded,directory):
    """Authenticate full-input engineering provenance without science gates."""
    binding=intent.get('prospective_calibration')
    require(type(binding)is dict and receipt.get('prospective_calibration')==binding
        and intent.get('qualification_only')is True and receipt.get('qualification_only')is True,
        'CAMPAIGN_PROSPECTIVE_ENGINEERING_ONLY')
    selected=_calibration_module().verify_retained(_raw(Path(directory)/'inputs/prospective-calibration-plan.json'),
        records,loaded['value'],loaded['raw_sha256'],binding)
    require(selected['config']==config and scope.get('videos')=={r['video']:r['provenance']['video_sha256']for r in records}
        and scope.get('test_media_opened')is False and scope.get('reference_images_opened')==0
        and scope.get('pose_files_opened')==0,'CAMPAIGN_PROSPECTIVE_FULL_INPUT_SCOPE')
    admission=_verified_signature(_json(Path(directory)/'prospective-admission.json'),loaded['public_key'])
    require(admission=={'schema_version':SCHEMA+'-prospective-admission','native_action_id':intent['native_action_id'],
        'prospective_calibration':binding,'max_snapshot_bytes':loaded['value']['max_snapshot_bytes'],
        'max_storage_bytes':intent['max_storage_bytes'],'qualification_only':True},'CAMPAIGN_PROSPECTIVE_ADMISSION')
    return deepcopy(binding)


def _cancel(output):
    """Only the original cancellation marker may be written after revocation."""
    path = Path(output)/'cancel'
    try:
        fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    except FileExistsError:
        require(path.is_file() and not path.is_symlink(),'CAMPAIGN_CANCEL_CHANGED'); return
    with os.fdopen(fd,'wb') as stream: stream.flush(); os.fsync(stream.fileno())
    _fsync_directory(path.parent)


def _bytes(root):
    total = 0
    for path in Path(root).rglob('*'):
        row=path.lstat()
        require(stat.S_ISREG(row.st_mode)or stat.S_ISDIR(row.st_mode),'CAMPAIGN_OUTPUT_LINK')
        if stat.S_ISREG(row.st_mode):
            require(row.st_nlink==1,'CAMPAIGN_OUTPUT_LINK');total += row.st_size
    return total


@contextmanager
def _inputs(p, config, directory, state, guard, *, engineering, approved_record_ids, prospective=None):
    if not engineering or prospective is not None:
        require(prospective is None or engineering and approved_record_ids is None,'CAMPAIGN_PROSPECTIVE_INPUT_MODE')
        with campaign_inputs.prepare(Path(p['dataset_root']),p['import_id'],
                dataset_digest=p['dataset_digest'],records_digest=config['records_digest'],
                private_parent=directory,max_bytes=p['max_snapshot_bytes'],guard=guard) as selected:
            try: yield selected
            finally: selected['state'].update(started=state.get('start_sent',False),drained=state.get('drained',False))
        return
    # This explicit local mode reuses the established deterministic 2+2 guard;
    # no caller-provided records or filesystem paths are trusted as a dataset.
    with ltx_probe_inputs.prepare(Path(p['dataset_root']),p['import_id'],
            expected_manifest_digest=p['dataset_digest'],snapshot_parent=directory,
            operation_state=state,cleanup_receipt=directory/'dataset-input-cleanup.json') as selected:
        records = selected['selected_records']
        if approved_record_ids is not None:
            require(type(approved_record_ids) is list and len(approved_record_ids)==4
                    and len(set(approved_record_ids))==4
                    and set(approved_record_ids)=={r['sample_id'] for r in records},'CAMPAIGN_ENGINEERING_SELECTION')
        require(spec.digest(records)==config['records_digest'],'CAMPAIGN_ENGINEERING_RECORDS')
        require(selected['input_scope']['snapshot_bytes']<=p['max_snapshot_bytes'],'CAMPAIGN_INPUT_STORAGE')
        scope={'schema_version':'ltx-campaign-training-inputs-v1','dataset_digest':p['dataset_digest'],
               'records_digest':spec.digest(records),
               'videos':{r['video']:r['provenance']['video_sha256'] for r in records},
               'test_media_opened':False,'reference_images_opened':0,'pose_files_opened':0,
               'source_guard_digest':spec.digest(selected['input_scope'])}
        scope['scope_digest']=spec.digest(scope)
        yield {'records':records,'snapshot_root':selected['snapshot_root'],'scope':scope}


def _body(p, image, inputs, output, snapshot, state_root, intent, resume):
    device=p['device']
    env={'CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':str(device),
         'TULSHE_NATIVE_GPU_UUID':p['gpu_uuid'],'TULSHE_NATIVE_GPU_LOCK':f'/shared/gpu{device}.lock',
         'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_IMPLICIT_TOKEN':'1',
         'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':'/jit','TRITON_CACHE_DIR':'/jit/triton',
         'TORCHINDUCTOR_CACHE_DIR':'/jit/inductor','HF_HOME':'/scratch/hf','XDG_CACHE_HOME':'/scratch/cache',
         'OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4',
         'CUBLAS_WORKSPACE_CONFIG':':4096:8'}
    if intent['qualification_only']: env['TULSHE_CAMPAIGN_ENGINEERING_QUALIFICATION']='1'
    mounts=[(Path(p['weights']),'/models',True),(snapshot,'/dataset',True),(inputs,'/probe',True),
            (output,'/output',False),(state_root/'devices'/str(device),'/shared',False),
            (Path(p['ffmpeg']),'/usr/local/bin/ffmpeg',True),
            (Path(p['signing_public_key_file']),'/run/campaign-public.key',True)]
    if resume is not None: mounts.append((Path(resume),'/resume',True))
    return {'Image':image['image_digest'],'User':f'{os.getuid()}:{os.getgid()}',
        'Entrypoint':['/opt/ltx/bin/python'],'Cmd':['-B','-m','ml.ltx_lab.campaign_runtime','parent'],
        'WorkingDir':'/opt/tulshe','Env':[key+'='+value for key,value in sorted(env.items())],
        'Labels':{probe.LABEL:intent['native_action_id'],'com.tulshe.campaign-native':intent['native_action_id']},
        'HostConfig':{'NetworkMode':'none','ReadonlyRootfs':True,'CapDrop':['ALL'],
            'SecurityOpt':['no-new-privileges'],'Memory':96*1024**3,'MemorySwap':96*1024**3,
            'PidsLimit':512,'NanoCpus':8*10**9,'Privileged':False,'Devices':[],'Binds':None,
            'RestartPolicy':{'Name':'no','MaximumRetryCount':0},
            'DeviceRequests':[{'Driver':'nvidia','DeviceIDs':[str(device)],'Capabilities':[['gpu']]}],
            'Tmpfs':{'/scratch':f'rw,noexec,nosuid,nodev,size=8g,mode=0700,uid={os.getuid()},gid={os.getgid()}',
                     '/jit':f'rw,exec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}'},
            'Mounts':[{'Type':'bind','Source':str(source.resolve()),'Target':target,'ReadOnly':readonly,
                       'BindOptions':{'Propagation':'rprivate'}} for source,target,readonly in mounts]}}


def _verify_result(result, child, native, intent, config, output, intent_sha):
    for value,suffix in [(child,'-child'),(native,'-container')]:
        require(value.get('schema_version')==SCHEMA+suffix and value.get('state')=='completed'
                and value.get('native_action_id')==intent['native_action_id']
                and value.get('intent_sha256')==intent_sha and type(value.get('device'))is int
                and value['device']==intent['device'] and value.get('gpu_uuid')==intent['gpu_uuid']
                and value.get('cuda_synchronized_before_exit')is True,'CAMPAIGN_NATIVE_DRAIN')
    require(native.get('child_reaped')is True and native.get('forced_termination')is False
            and native.get('mutex_held_through_cuda_drain')is True
            and native.get('qualification_only')is intent['qualification_only']
            and child.get('qualification_only')is intent['qualification_only'],'CAMPAIGN_NATIVE_DRAIN')
    require(child.get('result_sha256')==_sha(output/'training/result.json')
            and result.get('state')=='completed'and result.get('config_digest')==config['config_digest']
            and result.get('dataset_digest')==intent['dataset_digest']
            and result.get('matrix_digest')==config['matrix_digest']
            and result.get('recipe_digest')==config['recipe_digest']
            and result.get('records_digest')==config['records_digest']
            and type(result.get('physical_device'))is int and result['physical_device']==intent['device']
            and result.get('physical_uuid')==intent['gpu_uuid'],'CAMPAIGN_NATIVE_RESULT')
    t=result['training'];steps=config['steps'];start=intent['resume_checkpoint']['step']if intent['resume_checkpoint']else 0
    expected_resume=({'step':start,'manifest_sha256':intent['resume_checkpoint']['manifest_sha256']}
                     if intent['resume_checkpoint']else None)
    require(result.get('resumed_from')==expected_resume,'CAMPAIGN_NATIVE_RESUME_CHANGED')
    positive=lambda x:type(x)in{int,float}and math.isfinite(x)and x>0
    finite=lambda x:type(x)in{int,float}and math.isfinite(x)
    require(type(t.get('updates'))is int and t['updates']==steps
            and type(t.get('optimizer_steps'))is int and t['optimizer_steps']==steps
            and type(t.get('new_updates'))is int and t['new_updates']==steps-start
            and type(t.get('grad_norms'))is list and len(t['grad_norms'])==steps
            and all(positive(x)for x in t['grad_norms'])and positive(t.get('adapter_delta_l2'))
            and type(t.get('losses'))is list and len(t['losses'])==steps
            and all(finite(x)and x>=0 for x in t['losses'])
            and type(t.get('trainable_parameters'))is int and 0<t['trainable_parameters']<=10**9
            and type(t.get('peak_vram_bytes'))is int and 0<t['peak_vram_bytes']<=80*1024**3,
            'CAMPAIGN_NATIVE_UPDATES')
    require(result.get('deterministic_policy')==config.get('deterministic_policy'), 'CAMPAIGN_NATIVE_ADAPTER')
    manifest=_json(output/'training/adapter.json')
    require(all(manifest.get(key)==config[key]for key in ['config_digest','dataset_digest','records_digest','recipe_digest','recipe'])
            and manifest.get('base')==spec.base.snapshot_manifest()
            and manifest.get('schema_version')=='ltx-kubric-adapter-v1'
            and manifest.get('targets')==sorted(campaign.target_names(48,config['recipe']['modules']))
            and manifest.get('public_release_approved')is False,'CAMPAIGN_NATIVE_ADAPTER_MANIFEST')
    from .production import inspect_adapter
    inspected=inspect_adapter(output/'training'/ADAPTER_FILENAME,manifest)
    require(inspected['sha256']==result.get('adapter_sha256'),'CAMPAIGN_NATIVE_ADAPTER')
    elapsed=result.get('timing',{}).get('executor_wall_seconds')
    require(positive(elapsed)and elapsed<=config['max_wall_seconds'],'CAMPAIGN_NATIVE_TIME')
    require(_bytes(output)<=config['max_output_bytes']+1024**2,'CAMPAIGN_NATIVE_STORAGE')
    return t


def _attest(row,body,intent,state_root):
    probe.assert_container_device(row,intent,state_root)
    require(row['State']['Running']is False,'CAMPAIGN_HOST_ALREADY_RUNNING')
    for field in ['User','Entrypoint','Cmd','WorkingDir']:
        require(row['Config'].get(field)==body[field],'CAMPAIGN_CONTAINER_BODY_CHANGED')
    for field in ['NetworkMode','ReadonlyRootfs','CapDrop','SecurityOpt','Memory','MemorySwap','Tmpfs',
                  'PidsLimit','NanoCpus','Privileged','Devices','Binds','RestartPolicy']:
        require(row['HostConfig'].get(field)==body['HostConfig'][field],'CAMPAIGN_CONTAINER_BODY_CHANGED')
    expected=sorted((m['Target'],m['Source'],m['ReadOnly'])for m in body['HostConfig']['Mounts'])
    actual=sorted((m.get('Destination'),m.get('Source'),not m.get('RW'))for m in row['Mounts']if m.get('Type')=='bind')
    require(len(row['Mounts'])==len(expected)and actual==expected,'CAMPAIGN_CONTAINER_MOUNTS_CHANGED')


class _GuardedDocker:
    """Renew authority immediately before a peer eviction or native create/start."""
    def __init__(self,docker,guard):self.docker=docker;self.guard=guard
    def __getattr__(self,name):return getattr(self.docker,name)
    def create(self,*args,**kwargs):self.guard();return self.docker.create(*args,**kwargs)
    def start(self,*args,**kwargs):self.guard();return self.docker.start(*args,**kwargs)
    def stop(self,*args,**kwargs):self.guard();return self.docker.stop(*args,**kwargs)


def _execute(profile_path,config,scope,guard,progress,*,engineering,approved_record_ids=None,resume_from=None,_meter=None,prospective=None):
    meter=_meter or telemetry.Meter()
    guard();loaded=load_profile(profile_path);p=loaded['value'];image=loaded['image']
    selected_plan=None
    if prospective is not None:
        require(engineering is True and approved_record_ids is None and resume_from is None,
            'CAMPAIGN_PROSPECTIVE_FRESH_ENGINEERING_ONLY')
        selected_plan=_prospective(loaded,prospective)
        require(config==selected_plan['config']and scope.get('prospective_calibration')==selected_plan['binding'],
            'CAMPAIGN_PROSPECTIVE_CONFIG_CHANGED')
    require(type(config)is dict and config.get('physical_device')==p['device']
            and type(config.get('physical_device'))is int
            and config.get('dataset_digest')==p['dataset_digest']
            and config.get('config_digest')==spec.digest({k:v for k,v in config.items()if k!='config_digest'}),
            'CAMPAIGN_HOST_CONFIG')
    for name,cap in [('steps','max_steps'),('max_wall_seconds','max_wall_seconds'),('max_output_bytes','max_output_bytes')]:
        minimum={'steps':1,'max_wall_seconds':60,'max_output_bytes':1024**2}[name]
        require(type(config.get(name))is int and minimum<=config[name]<=p[cap],'CAMPAIGN_HOST_CONFIG_CAP')
    if not engineering:
        expected={'runtime_image_digest':image['image_digest'],'executor_digest':p['executor_digest'],
                  'engine_digest':p['engine_digest']}
        require(type(scope.get('runtime'))is dict and all(scope['runtime'].get(k)==v for k,v in expected.items()),
                'CAMPAIGN_QUALIFIED_RUNTIME_CHANGED')
        require(scope.get('max_pipeline_wall_seconds')==p['max_pipeline_wall_seconds'], 'CAMPAIGN_QUALIFIED_PIPELINE_CAP_CHANGED')
    action=scope['native_action_id'];require(type(action)is str and ID.fullmatch(action),'CAMPAIGN_HOST_ACTION')
    directory=Path(p['operation_root'])/action
    # Every existing namespace is status-only, including an empty failed mkdir.
    require(not directory.exists()and not directory.is_symlink(),'CAMPAIGN_ORIGINAL_STATUS_ONLY')
    def checked():
        guard()
        meter.check_deadline(p['max_pipeline_wall_seconds'])
        require(load_profile(profile_path)['raw_sha256']==loaded['raw_sha256'],'CAMPAIGN_HOST_PROFILE_CHANGED')
        if prospective is not None:
            _calibration_module()
            require(_sha(prospective['plan_path'])==prospective['plan_sha256'],'CAMPAIGN_PROSPECTIVE_PLAN_CHANGED')
    checked();_mkdir(directory)
    inputs=directory/'inputs';output=directory/'output'
    checked();_mkdir(inputs);checked();_mkdir(output)
    state={'native_action_id':action,'device':p['device'],'start_sent':False,'drained':False,'restored':False}
    def persist(path,value):checked();probe.write(path,value)
    if selected_plan is not None:
        # This original, signed single-operation admission precedes base reads,
        # full input copying, controller custody and every native effect.
        persist(inputs/'prospective-calibration-plan.json',selected_plan['plan'])
        persist(directory/'prospective-admission.json',_signed({'schema_version':SCHEMA+'-prospective-admission',
            'native_action_id':action,'prospective_calibration':selected_plan['binding'],
            'max_snapshot_bytes':p['max_snapshot_bytes'],'max_storage_bytes':scope['max_storage_bytes'],
            'qualification_only':True},loaded['key']))
    # Full base identity is verified before any model admission.
    checked();spec.verify_base(p['weights'])
    input_options={'engineering':engineering,'approved_record_ids':approved_record_ids}
    if prospective is not None:input_options['prospective']=selected_plan['binding']
    with _inputs(p,config,directory,state,checked,**input_options)as selected:
        records=selected['records'];campaign.validate_run(config,records)
        require(_bytes(directory)+config['max_output_bytes']+1024**2<=scope['max_storage_bytes'],
                'CAMPAIGN_HOST_STORAGE_RESERVATION')
        require(shutil.disk_usage(directory).free>=config['max_output_bytes']+1024**2,
                'CAMPAIGN_HOST_DISK_RESERVATION')
        resume=probe.resume_identity(Path(resume_from),config,records)if resume_from is not None else None
        require(resume is None or resume['step']<config['steps'],'CAMPAIGN_RESUME_FINISHED')
        intent={'schema_version':SCHEMA+'-intent',**scope,'qualification_only':engineering,
            'device':p['device'],'gpu_uuid':p['gpu_uuid'],'image_digest':image['image_digest'],
            'executor_digest':p['executor_digest'],'image_executor_digest':image['executor_digest'],
            'engine_digest':p['engine_digest'],'source_manifest_digest':spec.digest(p['source_sha256']),
            'dataset_digest':config['dataset_digest'],'config_digest':config['config_digest'],
            'matrix_digest':config['matrix_digest'],'recipe_digest':config['recipe_digest'],
            'input_scope_digest':selected['scope']['scope_digest'],'max_wall_seconds':config['max_wall_seconds'],
            'max_output_bytes':config['max_output_bytes'],'steps':config['steps'],
            'ffmpeg_sha256':p['ffmpeg_sha256'],'ffmpeg_size_bytes':p['ffmpeg_size_bytes'],
            'base_revision':spec.base.UPSTREAM_REVISION,'resume_checkpoint':resume,
            'resume_source_path':str(Path(resume_from).resolve())if resume is not None else None,
            'authorization':None,'host_source_sha256':p['host_source_sha256'],
            'telemetry_source_sha256':p['telemetry_source_sha256'],
            'max_pipeline_wall_seconds':p['max_pipeline_wall_seconds']}
        if not engineering:
            now=time.time();claims={'schema_version':SCHEMA+'-authorization',
                'intent_digest':spec.digest({k:v for k,v in intent.items()if k!='authorization'}),
                'not_before':now-5,'expires_at':now+config['max_wall_seconds']+120}
            intent['authorization']=_signed(claims,loaded['key'])
        persist(inputs/'config.json',config);persist(inputs/'records.json',records)
        persist(inputs/'input-scope.json',selected['scope']);persist(inputs/'intent.json',intent)
        persist(directory/'signed-intent.json',_signed(intent,loaded['key']))
        checked();gpu=probe._deployment(Path(p['deployment_root']));docker=gpu.Docker()
        try:
            with gpu.exclusive():
                checked();probe.verify_physical_uuid(p['device'],p['gpu_uuid'])
                deployed=gpu.applied(docker);gpu.assert_activation_faults_clear(p['device'])
                with probe.maintained(gpu,state):
                    meter.reserve(gpu.STATE,p['device'])
                    checked();identity=probe.prepare_peer(gpu,_GuardedDocker(docker,checked),directory,deployed,intent,state)
                    body=_body(p,image,inputs,output,selected['snapshot_root'],gpu.STATE,intent,intent['resume_source_path'])
                    inspected=docker.call('GET','/images/'+image['image_digest']+'/json')
                    require(inspected.get('Id')==image['image_digest']
                            and inspected['Config']['Labels'].get(probe.LABEL)==image['recipe_digest'],'CAMPAIGN_HOST_IMAGE_CHANGED')
                    persist(directory/'create-intent.json',{'name':'tulshe-campaign-'+action,
                        'body':body,'body_digest':spec.digest(body),'intent_sha256':spec.file_sha(inputs/'intent.json')})
                    checked();cid=docker.create('tulshe-campaign-'+action,body)
                    state['container_id']=cid
                    persist(directory/'container.json',{'id':cid,'body_digest':spec.digest(body)})
                    actual=docker.inspect(cid);_attest(actual,body,intent,gpu.STATE)
                    persist(directory/'start-intent.json',{'container_id':cid,'body_digest':spec.digest(body)})
                    checked();state['start_sent']=True;docker.start(cid)
                    started=time.monotonic();revoked=None;last_progress=None
                    while True:
                        row=docker.inspect(cid)
                        require(row['Id']==cid and row['Image']==image['image_digest'],'CAMPAIGN_CONTAINER_CHANGED')
                        if not row['State']['Running']:break
                        if revoked is None:
                            try:checked()
                            except BaseException as error:revoked=error;_cancel(output)
                        elapsed=time.monotonic()-started
                        if elapsed>config['max_wall_seconds']or _bytes(output)>config['max_output_bytes']+1024**2:_cancel(output)
                        path=output/'progress.jsonl'
                        if progress is not None and path.is_file()and path.stat().st_size<=1024**2:
                            lines=path.read_bytes().splitlines();latest=json.loads(lines[-1])if lines else None
                            if latest is not None and latest!=last_progress:
                                last_progress=latest;progress(latest)
                        if elapsed>config['max_wall_seconds']+180:
                            # This stop targets only our exact original container;
                            # it establishes no drain and deliberately retains the fence.
                            docker.stop(cid);raise ValueError('CAMPAIGN_NATIVE_DRAIN_TIMEOUT')
                        time.sleep(.25)
                    native=_json(output/'container-receipt.json');child=_json(output/'child-receipt.json')
                    intent_sha=spec.file_sha(inputs/'intent.json')
                    require(native.get('intent_sha256')==intent_sha and native.get('child_reaped')is True
                        and native.get('forced_termination')is False
                        and native.get('cuda_synchronized_before_exit')is True
                        and native.get('mutex_held_through_cuda_drain')is True,'CAMPAIGN_NATIVE_DRAIN')
                    gpu.drained(p['device']);state['drained']=True
                    prior=identity['prior_profile']
                    if prior:
                        require(deployed['cells'][prior]==identity['prior_record'],'CAMPAIGN_PRIOR_CHANGED')
                        gpu.activate_owned(docker,prior,deployed)
                    state['restored']=True
                    probe.write(directory/'campaign-custody.json',{'schema_version':SCHEMA+'-custody',
                        'native_action_id':action,'container_id':cid,'container_name':'tulshe-campaign-'+action,
                        'device':p['device'],'gpu_uuid':p['gpu_uuid'],'intent_sha256':intent_sha,
                        'prior_profile':prior,'prior_record':identity['prior_record'],
                        'drain_confirmed':True,'mutex_held_through_cuda_drain':True,
                        'prior_profile_restored':True})
                    if revoked is not None:raise revoked
                    checked();result=_json(output/'training/result.json')
                    training=_verify_result(result,child,native,intent,config,output,intent_sha)
                    if selected_plan is not None:
                        require(training['peak_vram_bytes']<=selected_plan['binding']['max_peak_vram_bytes'],
                            'CAMPAIGN_PROSPECTIVE_MEMORY_ENVELOPE')
                    receipt={'schema_version':SCHEMA+'-host','state':'completed',**scope,
                        **{k:intent[k]for k in ['dataset_digest','config_digest','matrix_digest','recipe_digest',
                            'image_digest','executor_digest','image_executor_digest','engine_digest','device','gpu_uuid']},
                        'intent_sha256':intent_sha,'container_id':cid,'container_body_digest':spec.digest(body),
                        'container_receipt_sha256':spec.file_sha(output/'container-receipt.json'),
                        'child_receipt_sha256':spec.file_sha(output/'child-receipt.json'),
                        'custody_receipt_sha256':spec.file_sha(directory/'campaign-custody.json'),
                        'result_sha256':spec.file_sha(output/'training/result.json'),
                        'adapter_manifest_sha256':spec.file_sha(output/'training/adapter.json'),
                        'adapter_sha256':result['adapter_sha256'],'qualification_only':engineering,
                        'execution':{**deepcopy(training),'all_finite':True},'elapsed_seconds':result['timing']['executor_wall_seconds'],
                        'output_bytes':_bytes(output),'custody':{'drain_confirmed':True,
                            'mutex_held_through_cuda_drain':True,'prior_profile_restored':True},
                        'quality_qualified':False,'release_qualified':False}
                    meter.release(gpu.STATE,p['device'],drained=state['drained'],restored=state['restored'])
        except BaseException as error:
            try:
                probe.write(directory/'failure.json',{'schema_version':SCHEMA+'-host-failure',
                    **scope,'error_class':type(error).__name__,'start_sent':state.get('start_sent',False),
                    'drained':state.get('drained',False),'restored':state.get('restored',False),
                    'status_only':True,'qualification_only':engineering})
            except(OSError,ValueError):pass
            if (state.get('start_sent')and not state.get('drained')
                    or state.get('peer_evicted')and not state.get('restored')):
                raise NativeUncertain('CAMPAIGN_NATIVE_UNCERTAIN')from error
            raise
        finally:docker.client.close()
    # The input context has now removed its private snapshot and both actual
    # controller/admission contexts have exited. Self-report signing/persistence
    # is explicitly excluded; executor wall time is never substituted here.
    resources=meter.finish(intent_sha256=intent_sha,config_digest=config['config_digest'],
        profile_sha256=loaded['raw_sha256'],maximum_seconds=p['max_pipeline_wall_seconds'])
    persist(directory/'resource-telemetry.json',resources)
    receipt.update(host_receipt_version=2,host_source_sha256=p['host_source_sha256'],
        telemetry_source_sha256=p['telemetry_source_sha256'],resource_telemetry=resources,
        resource_telemetry_sha256=spec.file_sha(directory/'resource-telemetry.json'))
    authenticated_telemetry(receipt,loaded,directory)
    signed=_signed(receipt,loaded['key']);persist(directory/'receipt.json',signed)
    return {**receipt,'receipt_path':str(directory/'receipt.json'),
        'receipt_sha256':spec.file_sha(directory/'receipt.json'),'intent_path':str(inputs/'intent.json'),
        'training_directory':str(output/'training'),'public_key_sha256':p['public_key_sha256']}


def execute(run, attempt, guard, progress=None):
    """Only the trusted coordinator calls this with an authority-renewing guard."""
    meter=telemetry.Meter()
    guard();require(type(run)is dict and type(attempt)is dict,'CAMPAIGN_HOST_SCOPE')
    require(run.get('id')==attempt.get('run_id')and run.get('campaign_id')==attempt.get('campaign_id')
        and spec.digest(run['config'])==run.get('config_sha256')
        and spec.digest(attempt['config'])==attempt.get('config_sha256'),'CAMPAIGN_HOST_SCOPE')
    config=attempt['config'].get('native_config');require(type(config)is dict,'CAMPAIGN_NATIVE_CONFIG_REQUIRED')
    require(config['dataset_digest']==run['config']['dataset_digest']
        and config['physical_device']==run['config']['device']
        and config['recipe_digest']==attempt['config']['recipe_digest'],'CAMPAIGN_HOST_SCOPE')
    require(config['max_wall_seconds']<=run['config']['budget']['max_wall_seconds']
        and config['max_output_bytes']<=run['config']['budget']['max_storage_bytes'],'CAMPAIGN_HOST_BUDGET')
    from .campaign_matrix import pipeline_cap
    pipeline=pipeline_cap(run['config']['execution_envelope'])
    require(pipeline<=run['config']['budget']['max_wall_seconds'],'CAMPAIGN_HOST_PIPELINE_BUDGET')
    scope={'run_id':run['id'],'attempt_id':attempt['id'],'campaign_id':run['campaign_id'],
        'head_epoch':run['head_epoch'],'workspace_id':run['workspace_id'],
        'run_config_sha256':run['config_sha256'],'attempt_config_sha256':attempt['config_sha256'],
        'native_action_id':attempt['native_action_id'],'campaign_matrix_digest':run['config']['matrix_digest'],
        'max_pipeline_wall_seconds':pipeline,
        'runtime':deepcopy(run['config']['runtime']),'max_storage_bytes':run['config']['budget']['max_storage_bytes']}
    return _execute(os.environ[CONFIG_ENV],config,scope,guard,progress,engineering=False,
                    resume_from=attempt['config'].get('resume_from'),_meter=meter)


def _verified_signature(envelope,public):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    require(type(envelope)is dict and set(envelope)=={'algorithm','claims','signature'}
            and envelope['algorithm']=='Ed25519'and type(envelope['claims'])is dict,
            'CAMPAIGN_HOST_SIGNATURE')
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            base64.b64decode(envelope['signature'],validate=True),spec.packed(envelope['claims']))
    except Exception as error:raise ValueError('CAMPAIGN_HOST_SIGNATURE')from error
    return envelope['claims']


def verify_host_receipt(result,run,attempt):
    """Read-only authentication for canonical persistence; never trust booleans.

    Reopens the exact signed original and its retained source/config/record,
    child/result/adapter/custody files. It neither contacts Docker nor reads
    dataset media, nor grants scientific or release qualification by itself.
    """
    require(type(result)is dict and type(run)is dict and type(attempt)is dict,'CAMPAIGN_RECEIPT_SCOPE')
    profile_path=verification_profile(result);host=verification_host(profile_path)
    loaded=host.load_profile(profile_path);p=loaded['value'];image=loaded['image']
    action=attempt.get('native_action_id');require(type(action)is str and ID.fullmatch(action),'CAMPAIGN_HOST_ACTION')
    directory=Path(p['operation_root'])/action;path=directory/'receipt.json'
    require(result.get('receipt_path')==str(path)and result.get('receipt_sha256')==_sha(path),
            'CAMPAIGN_RECEIPT_PATH')
    receipt=_verified_signature(_json(path),loaded['public_key'])
    require(result.get('intent_path')==str(directory/'inputs/intent.json')
            and result.get('training_directory')==str(directory/'output/training')
            and result.get('public_key_sha256')==p['public_key_sha256']
            and all(type(result.get(k))is type(v)and result[k]==v for k,v in receipt.items()),
            'CAMPAIGN_RECEIPT_RETURN_CHANGED')
    require(receipt.get('schema_version')==SCHEMA+'-host'and receipt.get('state')=='completed'
            and receipt.get('qualification_only')is False
            and receipt.get('quality_qualified')is False and receipt.get('release_qualified')is False,
            'CAMPAIGN_RECEIPT_STATE')
    require(run.get('id')==attempt.get('run_id')and run.get('campaign_id')==attempt.get('campaign_id')
            and spec.digest(run['config'])==run.get('config_sha256')
            and spec.digest(attempt['config'])==attempt.get('config_sha256'),'CAMPAIGN_RECEIPT_SCOPE')
    expected={'run_id':run['id'],'attempt_id':attempt['id'],'campaign_id':run['campaign_id'],
        'workspace_id':run['workspace_id'],'head_epoch':run['head_epoch'],'native_action_id':action,
        'run_config_sha256':run['config_sha256'],'attempt_config_sha256':attempt['config_sha256'],
        'campaign_matrix_digest':run['config']['matrix_digest'],'dataset_digest':run['config']['dataset_digest'],
        'runtime':run['config']['runtime'],'device':run['config']['device'],'gpu_uuid':p['gpu_uuid'],
        'image_digest':image['image_digest'],'executor_digest':p['executor_digest'],
        'image_executor_digest':image['executor_digest'],'engine_digest':p['engine_digest']}
    require(all(type(receipt.get(k))is type(v)and receipt[k]==v for k,v in expected.items())
            and receipt['device']==p['device'],'CAMPAIGN_RECEIPT_SCOPE')
    inputs=directory/'inputs';output=directory/'output'
    intent=_json(inputs/'intent.json');config=_json(inputs/'config.json');records=_json(inputs/'records.json')
    campaign.validate_run(config,records)
    require(config==attempt['config']['native_config']
            and _raw(inputs/'config.json')==spec.packed(config)
            and _raw(inputs/'records.json')==spec.packed(records),'CAMPAIGN_RECEIPT_CONFIG')
    require(_verified_signature(_json(directory/'signed-intent.json'),loaded['public_key'])==intent
            and intent.get('qualification_only')is False,'CAMPAIGN_RECEIPT_INTENT')
    require(all(type(intent.get(k))is type(v)and intent[k]==v for k,v in expected.items())
            and _sha(inputs/'intent.json')==receipt['intent_sha256'],'CAMPAIGN_RECEIPT_INTENT')
    for key in ['config_digest','recipe_digest','matrix_digest']:
        require(receipt.get(key)==intent.get(key)==config[key],'CAMPAIGN_RECEIPT_CONFIG')
    scope=_json(inputs/'input-scope.json')
    require(scope.get('scope_digest')==intent.get('input_scope_digest')
            and scope.get('scope_digest')==spec.digest({k:v for k,v in scope.items()if k!='scope_digest'})
            and scope.get('records_digest')==config['records_digest']
            and scope.get('dataset_digest')==config['dataset_digest']
            and scope.get('test_media_opened')is False,'CAMPAIGN_RECEIPT_INPUT_SCOPE')
    files={'container_receipt_sha256':output/'container-receipt.json',
        'child_receipt_sha256':output/'child-receipt.json','result_sha256':output/'training/result.json',
        'custody_receipt_sha256':directory/'campaign-custody.json',
        'adapter_manifest_sha256':output/'training/adapter.json'}
    for key,file in files.items():
        require(_sha(file)==receipt.get(key),'CAMPAIGN_RECEIPT_FILES_CHANGED')
    training=host._verify_result(_json(output/'training/result.json'),_json(output/'child-receipt.json'),
        _json(output/'container-receipt.json'),intent,config,output,receipt['intent_sha256'])
    require(receipt.get('execution')=={**training,'all_finite':True}
            and receipt.get('adapter_sha256')==_json(output/'training/adapter.json')['adapter_sha256'],
            'CAMPAIGN_RECEIPT_EXECUTION')
    create=_json(directory/'create-intent.json');container=_json(directory/'container.json')
    start=_json(directory/'start-intent.json');custody=_json(directory/'campaign-custody.json')
    require(create.get('body_digest')==spec.digest(create['body'])==receipt.get('container_body_digest')
            and container.get('id')==start.get('container_id')==custody.get('container_id')==receipt.get('container_id')
            and container.get('body_digest')==start.get('body_digest')==receipt['container_body_digest']
            and create.get('intent_sha256')==custody.get('intent_sha256')==receipt['intent_sha256']
            and custody.get('native_action_id')==action and custody.get('device')==p['device']
            and custody.get('gpu_uuid')==p['gpu_uuid']
            and all(custody.get(k)is True for k in ['drain_confirmed','mutex_held_through_cuda_drain','prior_profile_restored'])
            and (p['device']==4 or custody.get('prior_profile')is None and custody.get('prior_record')is None),
            'CAMPAIGN_RECEIPT_CUSTODY')
    if host is sys.modules[__name__]or spec.file_sha(host.__file__)==TELEMETRY_V2_HOST_SHA256:
        from .campaign_matrix import pipeline_cap
        require(receipt.get('max_pipeline_wall_seconds')==p['max_pipeline_wall_seconds']
            and pipeline_cap(run['config']['execution_envelope'])==p['max_pipeline_wall_seconds'],
            'CAMPAIGN_RESOURCE_RUN_ENVELOPE')
        host.authenticated_telemetry(receipt,loaded,directory)
    else:require('resource_telemetry'not in receipt and 'host_receipt_version'not in receipt,'CAMPAIGN_LEGACY_TELEMETRY_FORBIDDEN')
    return deepcopy(receipt)


def execute_engineering(profile_path, config, approved_record_ids=None, *, native_action_id=None,
                        resume_from=None, progress=None):
    """Explicit operator-only 2-train/2-validation engineering qualification.

    This function is never an HTTP route and grants no scientific registration.
    Reusing an action identifier, even after failure, is always status-only.
    """
    meter=telemetry.Meter()
    scope={'run_id':None,'attempt_id':None,'campaign_id':None,'head_epoch':None,'workspace_id':None,
        'run_config_sha256':None,'attempt_config_sha256':None,
        'native_action_id':native_action_id or 'campaign_'+secrets.token_hex(16),
        'campaign_matrix_digest':None,'runtime':None,
        'max_storage_bytes':config['max_output_bytes']+load_profile(profile_path)['value']['max_snapshot_bytes']+2*1024**2}
    return _execute(profile_path,config,scope,lambda:None,progress,engineering=True,
                    approved_record_ids=approved_record_ids,resume_from=resume_from,_meter=meter)


def execute_prospective_calibration(profile_path,plan_path,*,expected_profile_sha256,expected_plan_sha256,
        case_id,native_action_id,progress=None):
    """One explicitly pinned full-input engineering action, never a batch.

    Uses authenticated complete train/validation inputs, the original custody,
    drain and metering path. It grants no scientific or quality admission.
    """
    meter=telemetry.Meter();loaded=load_profile(profile_path)
    descriptor={'plan_path':str(plan_path),'plan_sha256':expected_plan_sha256,
        'profile_sha256':expected_profile_sha256,'case_id':case_id}
    selected=_prospective(loaded,descriptor);config=selected['config'];p=loaded['value']
    require(type(native_action_id)is str and ID.fullmatch(native_action_id),'CAMPAIGN_HOST_ACTION')
    scope={'run_id':None,'attempt_id':None,'campaign_id':None,'head_epoch':None,'workspace_id':None,
        'run_config_sha256':None,'attempt_config_sha256':None,'native_action_id':native_action_id,
        'campaign_matrix_digest':None,'runtime':None,'prospective_calibration':selected['binding'],
        'max_storage_bytes':config['max_output_bytes']+p['max_snapshot_bytes']+2*1024**2}
    return _execute(profile_path,config,scope,lambda:None,progress,engineering=True,
        _meter=meter,prospective=descriptor)
