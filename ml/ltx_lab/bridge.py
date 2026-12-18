"""Canonical two-A100 admission adapter and non-replaying lab client.

The control plane must reserve its lease-bound model_lab_native_actions row
before calling execute. Unknown attempts retain device custody for GET-only
reconciliation; restoration requires an authenticated drained terminal receipt.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager
import base64
import fcntl
import hashlib
import json
import os
import re
import secrets
import time

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ml.native.profiles import NativeError, require
from . import dataset, protocol, spec

STAGE_DIR = spec.ROOT / '.data/ltx-lab/profile'


def _private(path, maximum=65536):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
            and not path.stat().st_mode & 0o077 and 0 < path.stat().st_size <= maximum, 'LAB_PRIVATE_FILE')
    return path.read_bytes()


def _atomic(path, raw):
    temporary = path.with_name(path.name+'.'+secrets.token_hex(8))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream: stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, path)
    descriptor=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(descriptor)
    finally:os.close(descriptor)


def stage(*,current=True):
    value = protocol.loads(_private(STAGE_DIR/'stage.json'))
    require(value.get('profile_id') == spec.PROFILE_ID and re.fullmatch(r'[a-f0-9]{64}',str(value.get('executor_digest')))
            and re.fullmatch(r'sha256:[a-f0-9]{64}', str(value.get('runtime_image_digest'))), 'LAB_STAGE_PINS')
    if current:require(value['executor_digest']==spec.source_digest(),'LAB_EXECUTOR_SOURCE_CHANGED')
    require(value.get('stage_digest') == spec.digest({k:v for k,v in value.items() if k != 'stage_digest'}), 'LAB_STAGE_CHANGED')
    applied = protocol.loads(_private(spec.ROOT/'.data/two-a100/applied.json', 1024*1024))
    record = applied.get('cells', {}).get(spec.CELL)
    require(type(record) is dict and record.get('id') == value.get('container_id')
            and record.get('image') == value['runtime_image_digest'] and record.get('assigned_device') == 4,
            'LAB_CONTROLLER_CHANGED')
    require(applied.get('layout_sha256') == spec.file_sha(spec.ROOT/'infra/gpu/two-a100.json'), 'LAB_LAYOUT_CHANGED')
    return value


def readiness():
    """Read local staging metadata only; this never activates or contacts a GPU."""
    try: value = stage(); reason = None
    except (OSError, ValueError, KeyError) as error:
        value = {}; reason = getattr(error, 'code', 'LAB_EXECUTOR_NOT_STAGED')
    return {**spec.profile(), 'available': bool(value), 'unavailable_reason': reason,
        'runtime_image_digest': value.get('runtime_image_digest'), 'executor_digest': spec.source_digest(),
        'dataset_digest': dataset.dataset_manifest()['digest'], 'generation_calls': 0,
        'model_starts': 0, 'native_verified': False}


def _settings(config):
    value = config.get('parameters', config)
    mapping = {'num_frames': 'frame_count', 'max_execution_seconds': 'max_wall_seconds',
               'evaluation_seeds': 'eval_seeds'}
    fields = set(spec.settings({}))
    return spec.settings({mapping.get(k,k):v for k,v in value.items() if mapping.get(k,k) in fields})


class Client:
    def __init__(self, *, transport=None,current=True):
        self.stage = stage(current=current); self.root = STAGE_DIR/'requests'; self.root.mkdir(mode=0o700, exist_ok=True)
        require(not self.root.is_symlink() and not self.root.stat().st_mode & 0o077, 'LAB_REQUEST_SCOPE')
        self.key = _private(STAGE_DIR/'transport.key', 32); require(len(self.key) == 32, 'LAB_TRANSPORT_KEY')
        self.signer = serialization.load_pem_private_key(_private(STAGE_DIR/'signing-private.pem'), password=None)
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        require(isinstance(self.signer, Ed25519PrivateKey), 'LAB_POLICY_KEY')
        token = _private(STAGE_DIR/'service.token').decode().strip()
        require(re.fullmatch(r'[A-Za-z0-9_-]{32,128}', token), 'LAB_SERVICE_TOKEN')
        self.http = httpx.Client(base_url=f'http://127.0.0.1:{spec.PORT}', timeout=30, trust_env=False,
            follow_redirects=False, headers={'Authorization': 'Bearer '+token}, transport=transport)
    def close(self): self.http.close()
    @contextmanager
    def locked(self):
        fd = os.open(self.root/'.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try: fcntl.flock(fd, fcntl.LOCK_EX); yield
        finally: os.close(fd)
    def path(self, workspace, request):
        require(protocol.ident(workspace) and protocol.ident(request), 'REQUEST_SCOPE')
        return self.root/(spec.digest({'workspace':workspace,'request':request})+'.encrypted')
    def existing(self, workspace, request):
        return self.path(workspace, request).exists()
    def read(self, path):
        raw = _private(path, spec.MAX_BUNDLE_BYTES+65536)
        try: return protocol.loads(AESGCM(self.key).decrypt(raw[:12], raw[12:], path.name.encode()))
        except Exception: raise NativeError('LAB_REQUEST_CORRUPT') from None
    def write(self, path, value):
        nonce = secrets.token_bytes(12)
        _atomic(path, nonce+AESGCM(self.key).encrypt(nonce, spec.packed(value), path.name.encode()))
    def request(self, method, path, workspace, body=None):
        with self.http.stream(method, path, json=body, headers={'X-Workspace-ID':workspace}) as response:
            raw = bytearray()
            for part in response.iter_bytes(): raw.extend(part); require(len(raw)<=spec.MAX_BUNDLE_BYTES+65536,'RESULT_LIMIT')
            value = protocol.loads(raw, spec.MAX_BUNDLE_BYTES+65536)
            if response.status_code >= 400:
                error = NativeError(value.get('error',{}).get('code','LAB_HTTP_ERROR'))
                raise error
            return value
    def operation(self, workspace, request, run_id, attempt_id, settings, *, authority, cancelled, progress,recover_only=False):
        authority(); path = self.path(workspace, request)
        payload = {'settings': settings, 'dataset_digest': dataset.dataset_manifest()['digest'],
                   'run_id': run_id, 'attempt_id': attempt_id}
        fingerprint = spec.digest({'workspace':workspace,'request':request,'payload':payload,
            'runtime':self.stage['runtime_image_digest'],'executor':self.stage['executor_digest']})
        with self.locked():
            if path.exists():
                record = self.read(path); require(record['fingerprint']==fingerprint,'REQUEST_IDEMPOTENCY_CONFLICT'); first=False
            else:
                require(not recover_only,'LAB_RECOVERY_INTENT_MISSING')
                response_key = secrets.token_bytes(32)
                body = {'schema_version':'ltx-lab-operation-v1','request_id':request,'workspace_id':workspace,
                    'profile_id':spec.PROFILE_ID,'operation':'train_evaluate',
                    'runtime_image_digest':self.stage['runtime_image_digest'],'executor_digest':self.stage['executor_digest'],
                    'response_key':base64.b64encode(response_key).decode(),'payload':payload}
                claims = {'subject_id':request,'workspace_id':workspace,'profile_id':spec.PROFILE_ID,
                    'allowed':True,'epoch':1,'expires_at':(datetime.now(timezone.utc)+timedelta(seconds=spec.MAX_SECONDS+60)).isoformat(),
                    'request_sha256':spec.digest(body)}
                body['authorization'] = {'algorithm':'Ed25519','manifest':claims,
                    'signature':base64.b64encode(self.signer.sign(spec.packed(claims))).decode()}
                record = {'fingerprint':fingerprint,'body':body,'sent':True,'created_at':time.time()}
                # Persist sent intent before POST; an unknown acknowledgement is GET-only forever.
                self.write(path,record); first=True
        body=record['body']; state=None; deadline=time.monotonic()+spec.MAX_SECONDS+90
        def failed(saved):
            error=NativeError(saved['code']);error.native_terminal=True
            error.native_receipt=saved['native_receipt'];error.receipt_sha256=saved['receipt_sha256']
            raise error
        if record.get('verified_failure'):failed(record['verified_failure'])
        if record.get('verified_terminal'):
            authority()
            value=record['verified_terminal']
            require(value.get('receipt_sha256')==record.get('terminal_receipt_sha256'),'LAB_TERMINAL_CACHE_CHANGED')
            return value
        if first:
            authority()
            try:state=self.request('POST','/v1/native/operations',workspace,body)
            except (httpx.HTTPError,NativeError):pass
        while True:
            try:authority()
            except BaseException:
                try:self.request('POST','/v1/native/'+request+'/cancel',workspace)
                except Exception:pass
                raise
            if cancelled():self.request('POST','/v1/native/'+request+'/cancel',workspace)
            if state is None:state=self.request('GET','/v1/native/'+request+('/receipt'if recover_only else''),workspace)
            require(state.get('request_id')==request,'RESULT_SCOPE')
            if state['state'] in {'completed','failed','cancelled','purged'}:break
            require(state['state'] in {'queued','processing'} and time.monotonic()<deadline,'LAB_OPERATION_UNCERTAIN')
            progress('native-operation',0,1); time.sleep(1); state=None
        metadata=state.get('metadata',{})
        require(all(metadata.get(k)==v for k,v in {'workspace_id':workspace,'profile_id':spec.PROFILE_ID,
            'operation':'train_evaluate','runtime_image_digest':self.stage['runtime_image_digest'],
            'executor_digest':self.stage['executor_digest']}.items()),'RESULT_PINS')
        require(metadata.get('request_sha256')==body['authorization']['manifest']['request_sha256'],'RESULT_REQUEST_BINDING')
        if recover_only:
            require(metadata.get('native_confirmed')is True,'CHILD_CUDA_DRAIN_UNCONFIRMED')
            value={'operation':'train_evaluate','native_confirmed':True,'cleanup_only':True,
                'receipt_sha256':spec.digest(state),'native_receipt':state,'result':{},'bundle':{},'canonical_measurements':[]}
            record['verified_terminal']=value;record['terminal_receipt_sha256']=value['receipt_sha256'];self.write(path,record)
            return value
        if state['state']!='completed':
            error=NativeError(state.get('error_code')or'LAB_OPERATION_CANCELLED')
            error.native_terminal = metadata.get('native_confirmed') is True
            error.native_receipt=state if error.native_terminal else None
            error.receipt_sha256=spec.digest(state) if error.native_terminal else None
            if error.native_terminal:
                record['verified_failure']={'code':error.code,'native_receipt':state,'receipt_sha256':error.receipt_sha256}
                self.write(path,record)
            raise error
        value=protocol.decrypt_result(state.get('encrypted_result_base64'),protocol.b64(body['response_key'],32),workspace,request,spec.PROFILE_ID)
        require(value.get('operation')=='train_evaluate' and type(value.get('result'))is dict and type(value.get('bundle'))is dict,'LAB_RESULT')
        result=value['result']
        receipt=value.get('native_receipt',{})
        require(metadata.get('native_confirmed') is True and receipt.get('cuda_synchronized_before_exit') is True
            and receipt.get('child_reaped') is True and receipt.get('forced_termination') is False
            and receipt.get('executor_digest')==self.stage['executor_digest']
            and re.fullmatch(r'[a-f0-9]{64}',str(receipt.get('scope_sha256'))),'CHILD_CUDA_DRAIN_UNCONFIRMED')
        require(result.get('run_id')==run_id and result.get('attempt_id')==attempt_id
            and result.get('runtime_image_digest')==self.stage['runtime_image_digest']
            and result.get('executor_digest')==self.stage['executor_digest']
            and result.get('dataset_digest')==dataset.dataset_manifest()['digest']
            and result.get('settings_digest')==spec.digest(settings),'RESULT_PINS')
        authority();progress('native-operation',1,1)
        value['receipt_sha256']=spec.digest({'request_id':request,'metadata':metadata,'native_receipt':receipt,
            'result_sha256':spec.digest(result)})
        record['verified_terminal']=value;record['terminal_receipt_sha256']=value['receipt_sha256'];self.write(path,record)
        return value


def canonical_measurements(value, exp_row, config):
    """Map measured per-scene losses to the frozen public cohort, retaining raw proof."""
    result=value['result'];evaluation=config['evaluation'];scenes={s['sample_id']:s for s in dataset.dataset_manifest()['scenes']if s['split']=='evaluation'}
    require(result.get('base_checkpoint_digest')==spec.base.CHECKPOINT_DIGEST
        and re.fullmatch(r'[a-f0-9]{64}',str(result.get('adapter_sha256')))
        and result.get('settings_digest')==spec.digest(_settings(config)),'LAB_NATIVE_MEASUREMENT_PINS')
    known={}
    for sample in evaluation['samples']:
        source=sample['source_sample_id'];seed=sample['seed'];scene=scenes.get(source)
        require(scene is not None and sample['scene_seed']==scene['scene_seed'] and sample['prompt_digest']==scene['prompt_digest']
            and seed in (42,43) and (source,seed)not in known,'LAB_EVALUATION_COHORT')
        known[(source,seed)]=sample
    records=[];seen=set()
    for observed in result['measurements']:
        key=(observed['sample_id'],observed['seed'])
        if key not in known:continue
        sample=known[key]
        variant=observed['variant'];require(variant in {'baseline','candidate'},'LAB_MEASUREMENT_VARIANT')
        expected_version=spec.base.CHECKPOINT_DIGEST if variant=='baseline'else result['adapter_sha256']
        require(observed.get('version_id')==expected_version,'LAB_MEASUREMENT_VERSION')
        require(observed['prompt_digest']==sample['prompt_digest']and observed['settings_digest']==result['settings_digest']
            and observed['cohort_digest']==result['cohort_digest'],'LAB_MEASUREMENT_BINDING')
        metric=observed['metric_id']
        if metric not in {'heldout_denoising_loss','identity_similarity','reference_similarity','camera_compliance',
            'synchronized_denoising_seconds','peak_vram_bytes'}:continue
        uniqueness=(sample['id'],variant,metric);require(uniqueness not in seen,'LAB_MEASUREMENT_DUPLICATE');seen.add(uniqueness)
        records.append({**observed,'sample_id':sample['id'],'cohort_digest':evaluation['cohort_digest'],
            'reason':observed.get('reason')or'',
            'settings_digest':evaluation['settings_digest'],'version_id':('ltx25-base-49b093a3'if variant=='baseline'
                else'ltx25-candidate-'+exp_row['id'])})
    expected={(s['id'],variant)for s in evaluation['samples']for variant in ['baseline','candidate']}
    require({(r['sample_id'],r['variant'])for r in records if r['metric_id']=='heldout_denoising_loss'}==expected,
            'LAB_MEASUREMENT_INCOMPLETE')
    return records


def _custody_path(workspace, action):
    root=STAGE_DIR/'custody';root.mkdir(mode=0o700,exist_ok=True)
    require(not root.is_symlink()and not root.stat().st_mode&0o077,'LAB_CUSTODY_SCOPE')
    return root/(spec.digest({'workspace':workspace,'action':action})+'.json')


def restore(exp_row, authority):
    """After control-plane native_confirmed settlement, restore the frozen prior cell."""
    from infra.gpu import two_a100 as gpu
    action=exp_row['native_action_id'];path=_custody_path(exp_row['workspace_id'],action)
    saved=protocol.loads(_private(path))
    require(saved.get('action_id')==action and saved.get('workspace_id')==exp_row['workspace_id']
        and saved.get('attempt_id')==exp_row['native_attempt_id'] and saved.get('native_confirmed')is True,'LAB_RESTORE_UNCONFIRMED')
    if saved.get('restored')is True:return saved
    authority()
    with gpu.exclusive():
        docker=gpu.Docker()
        try:
            deployed=gpu.applied(docker);previous=saved['previous_profile']
            if previous:
                require(deployed['cells'].get(previous)==saved['previous_record'],'LAB_RESTORE_PROFILE_CHANGED')
                gpu.activate(docker,previous,training_action_id=action)
            else:
                with gpu.admission_maintenance(4,training_action_id=action):
                    row=docker.inspect(deployed['cells'][spec.CELL]['id']);gpu.attest_clone(spec.CELL,row,deployed['cells'][spec.CELL])
                    if row['State']['Running']:docker.stop(row['Id'])
                    gpu.drained(4)
        finally:docker.client.close()
    saved['restored']=True;saved['restored_at']=datetime.now(timezone.utc).isoformat()
    _atomic(path,spec.packed(saved))
    return saved


def execute(exp_row, config, authority, cancelled=lambda:False, progress=lambda *_:None,*,recover_only=False):
    """Run one reserved action; return proof for the caller's restoring transition.

    Required row additions: native_action_id and native_attempt_id. The caller
    marks preparing/running/restoring/done/uncertain via its fenced SQL state machine.
    It calls restore only after verified terminal proof establishes safe drain.
    """
    from infra.gpu import two_a100 as gpu
    action=exp_row['native_action_id'];attempt=exp_row['native_attempt_id']
    require(protocol.ident(action) and protocol.ident(attempt),'LAB_ACTION_SCOPE')
    settings=_settings(config); expected=stage(current=not recover_only); frozen=config.get('runtime',{})
    require(frozen.get('runtime_image_digest')==expected['runtime_image_digest']
        and frozen.get('executor_digest')==expected['executor_digest']
        and frozen.get('dataset_digest')==dataset.dataset_manifest()['digest'],'LAB_FROZEN_RUNTIME')
    authority(); previous=None; confirmed=False; docker=None;client=Client(current=not recover_only)
    custody_path=_custody_path(exp_row['workspace_id'],action)
    # Persistent SQL custody is authoritative between controller transitions.
    # Each transition uses the existing exclusive lock, maintenance and drain checks.
    try:
        existing=client.existing(exp_row['workspace_id'],action)
        require(not recover_only or existing,'LAB_RECOVERY_INTENT_MISSING')
        if existing:
            saved=protocol.loads(_private(custody_path));require(saved.get('attempt_id')==attempt,'LAB_CUSTODY_CHANGED')
        else:
            with gpu.exclusive():
                authority();docker=gpu.Docker(); deployment=gpu.applied(docker)
                if custody_path.exists():
                    saved=protocol.loads(_private(custody_path));require(saved.get('attempt_id')==attempt,'LAB_CUSTODY_CHANGED')
                else:
                    running=[key for key,row in deployment['cells'].items() if gpu.CELLS[key].device==4
                        and docker.inspect(row['id'])['State']['Running']]
                    require(len(running)<=1,'LAB_CONTROLLER_DRIFT');previous=running[0]if running else None
                    require(previous!=spec.CELL,'LAB_ORIGINAL_CUSTODY_MISSING')
                    saved={'workspace_id':exp_row['workspace_id'],'action_id':action,'attempt_id':attempt,
                        'previous_profile':previous,'previous_record':deployment['cells'].get(previous),
                        'native_confirmed':False,'restored':False}
                    _atomic(custody_path,spec.packed(saved))
                gpu.activate(docker,spec.CELL,training_action_id=action)
                docker.client.close();docker=None
        authority();progress('native-ready',1,1)
        try:
            value=client.operation(exp_row['workspace_id'],action,exp_row['id'],attempt,settings,
                authority=authority,cancelled=cancelled,progress=progress,recover_only=recover_only)
            confirmed=True
            if not recover_only and not value.get('cleanup_only'):
                value['canonical_measurements']=canonical_measurements(value,exp_row,config)
            elif recover_only:
                # A cached private completion can establish drain, but cleanup never republishes it.
                value={'operation':'train_evaluate','native_confirmed':True,'cleanup_only':True,
                    'receipt_sha256':value['receipt_sha256'],'result':{},'bundle':{},'canonical_measurements':[]}
            saved.update(native_confirmed=True,adapter_sha256=value['result'].get('adapter_sha256'),receipt_sha256=value['receipt_sha256'])
            _atomic(custody_path,spec.packed(saved))
            value['native_confirmed']=True;value['restoration_required']=not saved.get('restored',False)
            return value
        except NativeError as error:
            confirmed=bool(getattr(error,'native_terminal',False))
            if confirmed:
                saved.update(native_confirmed=True,receipt_sha256=error.receipt_sha256)
                _atomic(custody_path,spec.packed(saved))
            raise
    finally:
        client.close()
        if docker is not None:docker.client.close()
