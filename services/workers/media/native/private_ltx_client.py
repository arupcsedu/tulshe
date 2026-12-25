"""Canonical private media execution with one POST and durable GPU4 custody.

Each admitted canonical worker owns its own native action. The parent merely
observes. A lost acknowledgment is status-only; a returned unknown operation
retains SQL custody and the controller fence for explicit reconciliation.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import time

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import private_ltx_profile as p
from .validation import MediaError

CONFIG_FIELDS = {'schema_version','runtime_profile_file','stage_file','signing_private_key_file',
                 'receipt_public_key_file','service_token_file','requests_root','base_url'}


class NativeUncertain(MediaError):
    def __init__(self, code='PRIVATE_LTX_NATIVE_UNCERTAIN'):
        super().__init__(code,code)
        self.native_terminal = False


def _configuration(*, current=True):
    supplied = os.environ.get(p.CONFIG_ENV)
    p.require(supplied is not None, 'PRIVATE_LTX_NOT_CONFIGURED')
    config = p.load(supplied)
    p.require(type(config) is dict and set(config) == CONFIG_FIELDS
              and config['schema_version'] == p.SCHEMA, 'PRIVATE_LTX_CLIENT_PROFILE')
    launch = p.load(config['runtime_profile_file']); stage = p.load(config['stage_file'])
    device=p.device(launch)
    p.require(config['base_url']=='http://127.0.0.1:'+str(p.port(device))
              and p.device(stage)==device,'PRIVATE_LTX_CLIENT_PROFILE')
    p.pins({key:launch[key] for key in p.PIN_FIELDS})
    p.require(stage.get('profile_id') == p.PROFILE_ID and stage.get('runtime_image_digest') == launch['runtime_image_digest']
              and stage.get('executor_digest') == launch['executor_digest']
              and stage.get('runtime_profile_sha256') == p.file_sha(config['runtime_profile_file'])
              and type(stage.get('container_id')) is str, 'PRIVATE_LTX_STAGE_CHANGED')
    p.require(p.file_sha(config['receipt_public_key_file'])==launch['receipt_public_key_sha256']
              and stage.get('signing_public_key_sha256')==launch['signing_public_key_sha256']
              and stage.get('receipt_public_key_sha256')==launch['receipt_public_key_sha256'],
              'PRIVATE_LTX_POLICY_KEY_CHANGED')
    signing_key=serialization.load_pem_private_key(p.private_read(config['signing_private_key_file']),password=None)
    p.require(isinstance(signing_key,Ed25519PrivateKey)and hashlib.sha256(signing_key.public_key().public_bytes(
              serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()==launch['signing_public_key_sha256'],
              'PRIVATE_LTX_POLICY_KEY_CHANGED')
    if current:
        from services.model_lab import production
        p.require(launch['executor_digest'] == p.source_digest()
                  and launch['story_source_digest'] == p.story.source_digest()
                  and launch['binding_source_digest'] == production.source_digest(), 'PRIVATE_LTX_SOURCE_CHANGED')
    return config,launch,stage


def readiness():
    """Local immutable metadata only; no Docker, network, model start or GPU call."""
    try:
        _,launch,_ = _configuration()
        return {'available':True,'profile_id':p.PROFILE_ID,
                **{key:launch[key] for key in p.PIN_FIELDS},'source_digest':launch['executor_digest'],
                'physical_device':p.device(launch),
                'model_starts':0,'generation_calls':0,'native_serving_qualified':False}
    except (OSError,ValueError,KeyError,TypeError,MediaError):
        return {'available':False,'profile_id':p.PROFILE_ID,'model_starts':0,'generation_calls':0,
                'native_serving_qualified':False,'reason':'The exact private native profile is unavailable or changed.'}


def _request(client, method, path, body=None):
    with client.stream(method,path,json=body) as response:
        captured = bytearray()
        for part in response.iter_bytes():
            captured.extend(part); p.require(len(captured) <= p.MAX_RESPONSE, 'PRIVATE_LTX_RESPONSE_LIMIT')
        import json
        try: value = json.loads(captured)
        except ValueError: raise MediaError('PRIVATE_LTX_RESPONSE_JSON','PRIVATE_LTX_RESPONSE_JSON') from None
        p.require(type(value) is dict, 'PRIVATE_LTX_RESPONSE_JSON')
        return response.status_code,value


def _receipt(state, intent):
    p.require(type(state) is dict and state.get('request_id') == intent['request_id']
              and state.get('workspace_id') == intent['workspace_id'] and state.get('job_id') == intent['job_id']
              and state.get('state') in {'queued','processing','completed','cancelled','failed'},
              'PRIVATE_LTX_ATTEMPT_CHANGED')


def _intent_preview(intent):
    """Use only the scope durably bound to the original signed native request.

    Missing preview authority retains the five-second limit; a top-level flag
    or a longer duration alone can never extend observation or output bounds.
    """
    expected=intent.get('expected_metadata',{})
    p.require(type(expected)is dict,'PRIVATE_LTX_PREVIEW_INTENT')
    if 'preview_scope'not in expected:return None
    preview=expected['preview_scope']
    p.require('campaign_scope'not in expected and type(intent.get('parameters'))is dict,
              'PRIVATE_LTX_PREVIEW_INTENT')
    p.preview_scope(preview,prompt_digest=expected.get('prompt_digest'),
                    duration_seconds=intent['parameters'].get('duration_seconds'))
    p.require(type(expected.get('prompt_digest'))is str
              and p.SHA.fullmatch(expected['prompt_digest'])
              and type(expected.get('envelope_sha256'))is str
              and p.SHA.fullmatch(expected['envelope_sha256']), 'PRIVATE_LTX_PREVIEW_INTENT')
    normalized=p.story.settings('video-ltx25','Frozen private preview.',intent['parameters'])
    p.require(intent['parameters']==normalized and normalized['seed']==42
              and normalized['resolution']=='480p' and normalized['aspect_ratio']=='16:9'
              and normalized['num_inference_steps']==30,'PRIVATE_LTX_PREVIEW_INTENT')
    return preview


def _signed_metadata(value, intent, receipt_key):
    metadata = p.verify(value, receipt_key)
    expected = intent['expected_metadata']
    preview=_intent_preview(intent)
    p.require(('preview_scope'in metadata)==('preview_scope'in expected), 'PRIVATE_LTX_RECEIPT_CHANGED')
    p.require(preview is None or 'campaign_scope'not in metadata,'PRIVATE_LTX_RECEIPT_CHANGED')
    duration=preview['duration_seconds']if preview is not None else 5
    p.require(all(type(metadata.get(key)) is type(item) and metadata[key] == item for key,item in expected.items()),
              'PRIVATE_LTX_RECEIPT_CHANGED')
    p.require(metadata.get('native_execution_verified') is True and metadata.get('native_process_drained') is True
              and metadata.get('synthetic') is False and metadata.get('quality_qualified') is False
              and metadata.get('release_qualified') is False and metadata.get('codec') == 'h264+aac'
              and type(metadata.get('frame_count'))is int and metadata['frame_count'] == 24*duration
              and type(metadata.get('duration_ms'))is int and metadata['duration_ms'] == 1000*duration
              and metadata.get('width') == 854 and metadata.get('height') == 480
              and metadata.get('decode_sandbox',{}).get('full_decode') is True,
              'PRIVATE_LTX_RECEIPT_CHANGED')
    p.timeline_evidence(metadata, preview)
    from .private_ltx_adapter import validate_application
    validate_application(metadata.get('adapter_application'),variant=intent['context']['variant'],
                         adapter_sha256=metadata['approved_adapter_sha256'])
    return metadata


def _wait_drained(gpu, *, seconds=30,device=4):
    """Bounded read-only retry, with no process signaling or replacement start."""
    deadline = time.monotonic()+seconds
    while True:
        try: gpu.drained(p.physical_device(device)); return
        except (RuntimeError,OSError):
            if time.monotonic() >= deadline:
                raise MediaError('PRIVATE_LTX_DRAIN_UNCONFIRMED','PRIVATE_LTX_DRAIN_UNCONFIRMED') from None
            time.sleep(min(.1,max(0,deadline-time.monotonic())))


def _previous(gpu,docker,deployment,device=4):
    device=p.physical_device(device)
    active = [key for key,record in deployment['cells'].items()
              if gpu.CELLS[key].device == device and docker.inspect(record['id'])['State']['Running']]
    p.require(len(active) <= 1 and p.cell(device) not in active
              and (device==4 or not active), 'PRIVATE_LTX_PRIOR_CUSTODY_MISSING')
    previous = active[0] if active else None
    if previous: gpu.attest_clone(previous,docker.inspect(deployment['cells'][previous]['id']),deployment['cells'][previous])
    return previous


def _physical_context_guard(docker, prior_id, device):
    # Host-only dependency: the private image imports this client but does not
    # carry controller/probe infrastructure. Never substitute local /proc for
    # physical host compute-context ownership.
    from infra.gpu.ltx_campaign_probe import assert_pre_eviction_contexts
    return assert_pre_eviction_contexts(docker, prior_id, device=device)


def _prepare(gpu,docker,deployment,directory,intent,state):
    """Caller holds canonical controller lock and admission maintenance."""
    device=p.device(intent['context']);cell=p.cell(device)
    previous = _previous(gpu,docker,deployment,device)
    contexts = _physical_context_guard(docker, deployment['cells'][previous]['id'] if previous else None, device)
    custody = {'schema_version':p.SCHEMA,'context':intent['context'],'job_id':intent['job_id'],
               'intent_sha256':p.digest(intent),'previous_profile':previous,
               'previous_record':deployment['cells'].get(previous),'native_record':deployment['cells'][cell],
               'peer_stop_sent':False,'start_sent':False,'native_confirmed':False,'restored':False,
               'physical_context_guard':contexts}
    # This fsynced intent precedes the first peer stop, including failed stops.
    p.atomic(directory/'custody.json',custody,exclusive=True)
    state.update(custody)
    if previous:
        state['peer_stop_sent'] = True
        p.atomic(directory/'custody.json',state)
        docker.stop(custody['previous_record']['id'])
    _wait_drained(gpu,device=device); gpu.assert_activation_faults_clear(device)
    p.require(gpu.hardware(device) >= gpu.CELLS[cell].free_mib, 'PRIVATE_LTX_INSUFFICIENT_MEMORY')
    state['start_sent'] = True; p.atomic(directory/'custody.json',state)
    gpu.activate_owned(docker,cell,deployment)
    return state


def _restore(gpu,docker,deployment,directory,state):
    p.require(state.get('native_confirmed') is True, 'PRIVATE_LTX_RESTORE_UNCONFIRMED')
    p.require(type(state.get('context'))is dict,'PRIVATE_LTX_RESTORE_UNCONFIRMED')
    device=p.device(state['context']);cell=p.cell(device)
    record = deployment['cells'][cell]
    p.require(record == state['native_record'], 'PRIVATE_LTX_NATIVE_CELL_CHANGED')
    native = docker.inspect(record['id']); gpu.attest_clone(cell,native,record)
    if native['State']['Running']: docker.stop(record['id'])
    _wait_drained(gpu,device=device); gpu.assert_activation_faults_clear(device)
    previous = state['previous_profile']
    if previous:
        p.require(deployment['cells'].get(previous) == state['previous_record'], 'PRIVATE_LTX_PRIOR_PROFILE_CHANGED')
        gpu.activate_owned(docker,previous,deployment)
        restored = docker.inspect(state['previous_record']['id'])
        gpu.attest_clone(previous,restored,state['previous_record'])
        p.require(restored['State']['Running'] is True, 'PRIVATE_LTX_RESTORE_UNCONFIRMED')
    state.update(restored=True,restored_at=datetime.now(timezone.utc).isoformat())
    p.atomic(directory/'custody.json',state)
    return state


def _host_failure(gpu,directory,intent,state,error):
    value = {'schema_version':p.SCHEMA,'job_id':intent['job_id'],'context':intent['context'],
             'intent_sha256':p.digest(intent),'start_sent':state.get('start_sent',False),
             'peer_stop_sent':state.get('peer_stop_sent',False),'native_confirmed':state.get('native_confirmed',False),
             'restored':state.get('restored',False),'error_class':type(error).__name__,
             'error_code':getattr(error,'code','PRIVATE_LTX_HOST_FAILURE'),'status_only':True}
    path = directory/'failure.json'
    if not path.exists(): p.atomic(path,value,exclusive=True)
    if (state.get('start_sent') and not state.get('native_confirmed')) or (state.get('peer_stop_sent') and not state.get('restored')):
        gpu.fence_controller(p.device(intent['context']),{'reason':'private_ltx_native_or_restore_unconfirmed',
                               'native_action_id':intent['context']['native_action_id'],'job_id':intent['job_id']})


def _observe(client,intent,*,first_body=None,cancelled=lambda:False,guard=lambda:None):
    """At most one generate POST; all ambiguous observations use GET."""
    execution_seconds=p.execution_seconds(_intent_preview(intent))
    path='/v1/private-evaluations/'+intent['request_id']; state=None
    if first_body is not None:
        # Revocation/cancellation observed here can never authorize a new POST.
        guard()
        if cancelled():raise InterruptedError('Private LTX cancelled before native submission')
        try:
            code,state=_request(client,'POST','/v1/private-evaluations',first_body)
            if code != 202: state=None
        except (httpx.HTTPError,MediaError): state=None
    deadline=time.monotonic()+execution_seconds+60; cancellation_sent=False
    while True:
        stopping=cancelled()
        try: guard()
        except Exception: stopping=True
        if stopping and not cancellation_sent:
            cancellation_sent=True
            try: _request(client,'POST',path+'/cancel')
            except (httpx.HTTPError,MediaError): pass
            deadline=min(deadline,time.monotonic()+60)
        if state is not None:
            _receipt(state,intent)
            if state['state'] in {'completed','failed','cancelled'}: return state
        if time.monotonic() >= deadline: raise NativeUncertain()
        try:
            code,next_state=_request(client,'GET',path)
            if code == 200: state=next_state
            elif code == 404: raise NativeUncertain('PRIVATE_LTX_ORIGINAL_NOT_OBSERVED')
            else: state=None
        except httpx.HTTPError: state=None
        time.sleep(.25)


def _completed(job,bridge,directory,intent,state,receipt_key):
    """Recover an already restored completion without acquiring/starting a GPU."""
    p.require(state.get('restored')is True and state.get('intent_sha256')==p.digest(intent),
              'PRIVATE_LTX_RESTORE_UNCONFIRMED')
    signed_receipt=p.load(directory/'result.json')['metadata']
    metadata=_signed_metadata(signed_receipt,intent,receipt_key)
    output=directory/'output.mp4';receipt_sha=p.digest(signed_receipt)
    p.require(output.is_file()and not output.is_symlink()and p.file_sha(output)==metadata['sha256'],
              'PRIVATE_LTX_OUTPUT_CHANGED')
    from .story_video_runtime import validate_output
    decoded=validate_output(output,'video-ltx25',intent['parameters'],has_master=False)
    p.require(decoded['sha256']==metadata['sha256'],'PRIVATE_LTX_OUTPUT_CHANGED')
    bridge.guard(job)
    bridge.native_state(job,'done',{'native_process_drained':True,'output_sha256':metadata['sha256'],
        'native_receipt_sha256':receipt_sha,'prior_profile_restored':True,'custody_receipt_sha256':p.digest(state)})
    # Private lease-audit tokens remain solely in the signed owner-private receipt.
    public_metadata={key:value for key,value in metadata.items()if key!='context'}
    return output,'video/mp4',{**public_metadata,'native_receipt_sha256':receipt_sha,
        'prior_profile_restored':True,'custody_receipt_sha256':p.digest(state),
        'native_artifact_purged':state.get('native_artifact_purged')is True}


def _delete_original(config,intent):
    token=p.private_read(config['service_token_file']).decode().strip()
    with httpx.Client(base_url=config['base_url'],timeout=httpx.Timeout(5,connect=2),
        headers={'Authorization':'Bearer '+token,'X-Workspace-ID':intent['workspace_id']},
        follow_redirects=False,trust_env=False)as http:
        code,value=_request(http,'DELETE','/v1/private-evaluations/'+intent['request_id'])
    return code==200 and value.get('request_id')==intent['request_id']and value.get('deleted')is True and value.get('pending')is False


def _run(job,cancelled,*,recover_only):
    from services.api import model_lab_production_jobs as bridge
    from infra.gpu import two_a100 as gpu
    config,launch,stage=_configuration(current=not recover_only)
    ctx=job['payload']['model_lab_production_context']; p.context(ctx)
    device=p.device(ctx);cell=p.cell(device)
    p.require(device==p.device(launch),'PRIVATE_LTX_DEVICE_CHANGED')
    root=Path(config['requests_root']); p.require(root.resolve()==root and root.is_dir() and not root.stat().st_mode&0o077,'PRIVATE_LTX_DIRECTORY')
    directory=root/p.digest({'workspace':job['workspace_id'],'job':job['id'],'action':ctx['native_action_id']})
    if recover_only: p.require(directory.is_dir(),'PRIVATE_LTX_RECOVERY_INTENT_MISSING')
    else: directory.mkdir(mode=0o700,exist_ok=True)
    p.require(directory.resolve()==directory and not directory.stat().st_mode&0o077,'PRIVATE_LTX_DIRECTORY')
    intent_path=directory/'intent.json'; first_body=None
    if not intent_path.exists():
        p.require(not recover_only,'PRIVATE_LTX_RECOVERY_INTENT_MISSING')
        native=bridge.native_context(job); pair=native['pair']; bridge.guard(job)
        p.require(pair['runtime']['runtime_image_digest']==launch['runtime_image_digest']
                  and pair['runtime']['executor_digest']==launch['executor_digest']
                  and pair['runtime']['source_digest']==launch['executor_digest']
                  and p.device(pair['runtime'])==device
                  and (device==4 or pair['runtime'].get('gpu_uuid')==launch['physical_uuid']),
                  'PRIVATE_LTX_RUNTIME_CHANGED')
        parameters=p.story.settings('video-ltx25',pair['prompt'],pair['parameters'])
        if 'preview_scope'in pair:p.preview_scope(pair['preview_scope'])
        p.parameters(pair['prompt'],parameters,scope=pair.get('campaign_scope'),preview=pair.get('preview_scope'))
        with bridge.local_sources(job) as sources:
            from .story_video_client import _sources
            assets=_sources(job['payload']['conditioning_refs'],job['workspace_id'],parameters,0,sources.get('reference'),None)
        at=datetime.now(timezone.utc)
        body={'schema_version':p.SCHEMA,'request_id':ctx['native_attempt_id'],'workspace_id':job['workspace_id'],
              'job_id':job['id'],'context':ctx,'pins':{key:launch[key]for key in p.PIN_FIELDS},
              'source_adapter_campaign_id':pair['source_adapter_campaign_id'],'adapter_sha256':pair['adapter_sha256'],
              'approval_digest':pair['approval_digest'],'prompt':pair['prompt'],'prompt_digest':pair['prompt_digest'],
              'reference_digest':pair.get('reference_digest'),'settings_digest':pair['settings_digest'],
              'command_digest':pair['command_digests'][ctx['variant']],'parameters':parameters,
              'conditioning_refs':job['payload']['conditioning_refs'],'assets':assets,
              'issued_at':at.isoformat(),'expires_at':(at+timedelta(seconds=p.execution_seconds(pair.get('preview_scope'))+60)).isoformat()}
        if 'campaign_scope'in pair:
            p.campaign_scope(pair['campaign_scope'],seed=parameters['seed'],variant=ctx['variant'])
            body['campaign_scope']=pair['campaign_scope']
        if 'preview_scope'in pair:body['preview_scope']=pair['preview_scope']
        key=serialization.load_pem_private_key(p.private_read(config['signing_private_key_file']),password=None)
        p.require(isinstance(key,Ed25519PrivateKey),'PRIVATE_LTX_SIGNING_KEY')
        first_body=p.signed(body,key)
        expected={**body['pins'],'context':ctx,'pair_digest':ctx['pair_digest'],'variant':ctx['variant'],
                  'canonical_job_id':job['id'],'request_id':body['request_id'],'workspace_id':job['workspace_id'],
                  'campaign_id':ctx['campaign_id'],'head_epoch':ctx['head_epoch'],
                  **{key_:body[key_] for key_ in ['source_adapter_campaign_id','approval_digest','prompt_digest','reference_digest','settings_digest','command_digest']},
                  'adapter_sha256':pair['adapter_sha256']if ctx['variant']=='candidate'else None,
                  'approved_adapter_sha256':pair['adapter_sha256'],'envelope_sha256':p.digest(first_body),
                  'physical_device':device}
        if 'campaign_scope'in body:expected['campaign_scope']=body['campaign_scope']
        if 'preview_scope'in body:expected['preview_scope']=body['preview_scope']
        intent={'schema_version':p.SCHEMA,'job_id':job['id'],'workspace_id':job['workspace_id'],
                'request_id':body['request_id'],'context':ctx,'expected_metadata':expected,'parameters':parameters,
                'runtime_image_digest':launch['runtime_image_digest'],'created_at':at.isoformat()}
        p.atomic(intent_path,intent,exclusive=True)
    else:
        intent=p.load(intent_path); recover_only=True
        p.require(intent['context']==ctx and intent['job_id']==job['id']and intent['workspace_id']==job['workspace_id'],
                  'PRIVATE_LTX_RECOVERY_SCOPE')
    _intent_preview(intent)
    state={}; output=directory/'output.mp4'
    receipt_key=p.public_key(p.private_read(config['receipt_public_key_file']))
    token=p.private_read(config['service_token_file']).decode().strip()
    if recover_only and (directory/'custody.json').is_file():
        cached=p.load(directory/'custody.json')
        if cached.get('restored')is True:
            return _completed(job,bridge,directory,intent,cached,receipt_key)
    with gpu.exclusive():
        docker=gpu.Docker()
        try:
            deployment=gpu.applied(docker)
            p.require(deployment['cells'].get(cell,{}).get('id')==stage['container_id']
                      and deployment['cells'][cell]['image']==launch['runtime_image_digest'],'PRIVATE_LTX_CONTROLLER_CHANGED')
            if not recover_only: bridge.native_state(job,'preparing')
            # The controller authenticates this one executing canonical job and
            # its bound native action; no queued sibling or foreign job is exempt.
            with gpu.admission_maintenance(device,training_action_id=ctx['native_action_id'],active_job_id=job['id'],
                                           cleanup_only=recover_only):
                try:
                    if recover_only:
                        state=p.load(directory/'custody.json')
                        p.require(state['intent_sha256']==p.digest(intent),'PRIVATE_LTX_CUSTODY_CHANGED')
                    else:
                        bridge.guard(job); gpu.assert_activation_faults_clear(device)
                        owned={record['id']for record in deployment['cells'].values()}
                        p.require(not gpu.foreign_allocations(docker,device,owned),'PRIVATE_LTX_FOREIGN_ALLOCATION')
                        _prepare(gpu,docker,deployment,directory,intent,state)
                        bridge.native_state(job,'running')
                    if (directory/'result.json').is_file():
                        saved=p.load(directory/'result.json');metadata=_signed_metadata(saved['metadata'],intent,receipt_key)
                        p.require(output.is_file()and not output.is_symlink()and p.file_sha(output)==metadata['sha256'],
                                  'PRIVATE_LTX_OUTPUT_CHANGED')
                        state['native_confirmed']=True;p.atomic(directory/'custody.json',state)
                        bridge.native_state(job,'restoring',{'native_process_drained':True})
                        _restore(gpu,docker,deployment,directory,state)
                    else:
                        with httpx.Client(base_url=config['base_url'],timeout=httpx.Timeout(5,connect=2),
                            headers={'Authorization':'Bearer '+token,'X-Workspace-ID':job['workspace_id']},
                            follow_redirects=False,trust_env=False)as client:
                            if not recover_only:
                                code,health=_request(client,'GET','/healthz')
                                p.require(code==200 and all(health.get(key)==value for key,value in p.health(launch,ready=True).items()),
                                          'PRIVATE_LTX_HEALTH_CHANGED')
                            receipt=_observe(client,intent,first_body=first_body, cancelled=cancelled,
                                             guard=lambda:bridge.guard(job))
                        # Completed outputs require a worker signature. Failed or
                        # cancelled attempts may establish physical drain only
                        # after the exact worker is stopped and verified empty.
                        metadata=_signed_metadata(receipt['metadata'],intent,receipt_key)if receipt['state']=='completed'else None
                        state['native_confirmed']=True; p.atomic(directory/'custody.json',state)
                        bridge.native_state(job,'restoring',{'native_process_drained':metadata is not None})
                        if metadata is not None:
                            data=base64.b64decode(receipt.get('video_base64',''),validate=True)
                            p.require(1024<=len(data)<=p.story.MAX_BYTES and len(data)==metadata['size_bytes']
                                      and hashlib.sha256(data).hexdigest()==metadata['sha256'],'PRIVATE_LTX_OUTPUT_CHANGED')
                            if output.exists():p.require(p.file_sha(output)==metadata['sha256'],'PRIVATE_LTX_OUTPUT_CHANGED')
                            else:
                                fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                                with os.fdopen(fd,'wb')as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
                            p.atomic(directory/'result.json',{'metadata':receipt['metadata'],'state':'completed'})
                            # Transfer only after the signed receipt and bytes
                            # are durable locally. Recovery then uses this cache.
                            try:state['native_artifact_purged']=_delete_original(config,intent)
                            except (httpx.HTTPError,MediaError):state['native_artifact_purged']=False
                            p.atomic(directory/'custody.json',state)
                        _restore(gpu,docker,deployment,directory,state)
                        if metadata is None:
                            bridge.native_state(job,'done',{'native_process_drained':True,'failed':True,'prior_profile_restored':True})
                            raise MediaError('PRIVATE_LTX_NATIVE_FAILED','PRIVATE_LTX_NATIVE_FAILED')
                    return _completed(job,bridge,directory,intent,state,receipt_key)
                except BaseException as error:
                    _host_failure(gpu,directory,intent,state,error)
                    if not state.get('restored'):
                        try:bridge.native_state(job,'uncertain',{'status_only':True,'native_process_drained':False})
                        except Exception:pass
                    raise
        finally:docker.client.close()


def execute_variant(job,cancelled=lambda:False):
    return _run(job,cancelled,recover_only=False)


def recover_variant(job,cancelled=lambda:False):
    return _run(job,cancelled,recover_only=True)


def _discard_local(config,job,ctx):
    root=Path(config['requests_root'])
    directory=root/p.digest({'workspace':job['workspace_id'],'job':job['id'],'action':ctx['native_action_id']})
    p.require(directory.resolve()==directory,'PRIVATE_LTX_PURGE_SCOPE')
    if not directory.exists():return True
    intent=p.load(directory/'intent.json')
    p.require(intent['job_id']==job['id']and intent['workspace_id']==job['workspace_id']and intent['context']==ctx,
              'PRIVATE_LTX_PURGE_SCOPE')
    output=directory/'output.mp4'
    if output.exists()or output.is_symlink():
        p.require(not output.is_symlink()and output.stat().st_nlink==1,'PRIVATE_LTX_PURGE_SCOPE')
        output.unlink()
    return True


def _offline_purge(config,launch,stage,job,ctx):
    """Delete only an attested stopped cell's scoped store; never start a model."""
    from infra.gpu import two_a100 as gpu
    from .story_video_server import StoryVideoStore
    from types import SimpleNamespace
    with gpu.exclusive():
        docker=gpu.Docker()
        try:
            cell=p.cell(p.device(launch))
            deployed=gpu.applied(docker);record=deployed['cells'].get(cell)
            p.require(record and record['id']==stage['container_id']and record['image']==launch['runtime_image_digest'],
                      'PRIVATE_LTX_PURGE_RUNTIME_CHANGED')
            row=docker.inspect(record['id']);gpu.attest_clone(cell,row,record)
            if row['State']['Running']:return False
            runtime=Path(config['runtime_profile_file']).parent/'cell'
            attempts=runtime/'attempts'
            p.require(attempts.resolve()==attempts,'PRIVATE_LTX_PURGE_SCOPE')
            if not attempts.exists():return True
            # The server's filesystem owner lock excludes even a changed or
            # unexpectedly surviving private-store process. No generator exists.
            generator=SimpleNamespace(root=runtime/'inputs',max_output_bytes=p.story.MAX_BYTES)
            store=StoryVideoStore(attempts,generator)
            try:
                if store.file(ctx['native_attempt_id']).exists():
                    state=store.get(ctx['native_attempt_id'],job['workspace_id'])
                    p.require(state.get('job_id')in{None,job['id']},'PRIVATE_LTX_PURGE_SCOPE')
                result=store.purge(ctx['native_attempt_id'],job['workspace_id'])
                return result.get('deleted')is True and result.get('pending')is False
            finally:store.owner.close()
        finally:docker.client.close()


def purge_variant(job):
    """Retention hook for a canonical minimal job row; GET/DELETE or offline only.

    This accepts no caller paths, creates no inference and never activates a
    stopped runtime. A busy/unavailable identity returns False for the existing
    purge queue to retry; it cannot acknowledge another runtime's deletion.
    """
    try:
        p.require(type(job)is dict and all(type(job.get(key))is str and p.ID.fullmatch(job[key])
                  for key in ['id','workspace_id']),'PRIVATE_LTX_PURGE_SCOPE')
        payload=job['payload'];p.require(payload.get('internal_purpose')=='model_lab_production','PRIVATE_LTX_PURGE_SCOPE')
        ctx=p.context(payload['model_lab_production_context'])
        config,launch,stage=_configuration(current=False)
        p.require(payload['runtime_image_digest']==launch['runtime_image_digest'],'PRIVATE_LTX_PURGE_RUNTIME_CHANGED')
        token=p.private_read(config['service_token_file']).decode().strip()
        deleted=False
        try:
            with httpx.Client(base_url=config['base_url'],timeout=httpx.Timeout(3,connect=1),
                headers={'Authorization':'Bearer '+token,'X-Workspace-ID':job['workspace_id']},
                follow_redirects=False,trust_env=False)as http:
                code,health=_request(http,'GET','/healthz')
                p.require(code==200 and health.get('profile_id')==p.PROFILE_ID
                          and health.get('schema_version')==p.SCHEMA
                          and all(health.get(key)==launch[key]for key in p.PIN_FIELDS),
                          'PRIVATE_LTX_PURGE_RUNTIME_CHANGED')
                path='/v1/private-evaluations/'+ctx['native_attempt_id'];code,state=_request(http,'GET',path)
                if code==200:
                    p.require(state.get('request_id')==ctx['native_attempt_id']and state.get('workspace_id')==job['workspace_id']
                              and state.get('job_id')in{None,job['id']},'PRIVATE_LTX_PURGE_SCOPE')
                elif code!=404:raise MediaError('PRIVATE_LTX_PURGE_UNAVAILABLE','PRIVATE_LTX_PURGE_UNAVAILABLE')
                code,result=_request(http,'DELETE',path)
                deleted=(code==200 and result.get('request_id')==ctx['native_attempt_id']
                         and result.get('deleted')is True and result.get('pending')is False)
        except (httpx.HTTPError,MediaError):
            deleted=_offline_purge(config,launch,stage,job,ctx)
        return deleted and _discard_local(config,job,ctx)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,MediaError):
        return False
