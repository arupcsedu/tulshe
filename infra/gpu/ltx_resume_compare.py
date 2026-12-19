"""CPU-only, pinned-plan comparison of fresh/interrupted/resumed native probes.

The expected plan hash is an independent operator input. All native evidence
must be retained privately. This tool never qualifies main-application resume,
camera quality, curriculum techniques or release.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct

SHA=re.compile(r'^[a-f0-9]{64}$')
NAME=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')
SCHEMA='ltx-broader-resume-plan-v1'
MAX_FILE=1024**3


def require(value,code):
    if not value:raise ValueError(code)


def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()


def private_bytes(path,maximum=16*1024**2):
    path=Path(path)
    require(path.is_absolute()and path.resolve()==path
        and not any(p.is_symlink()for p in [path,*path.parents]),'RESUME_COMPARISON_PATH')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and not before.st_mode&0o077
            and before.st_nlink==1 and 0<before.st_size<=maximum,'RESUME_COMPARISON_PRIVATE_FILE')
        raw=stream.read(maximum+1);after=os.fstat(stream.fileno());entry=path.stat(follow_symlinks=False)
    seal=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
    require(seal(before)==seal(after)==seal(entry)and len(raw)==before.st_size,'RESUME_COMPARISON_FILE_CHANGED')
    return raw


def read_json(path):return json.loads(private_bytes(path))
def file_sha(path):return hashlib.sha256(private_bytes(path,MAX_FILE)).hexdigest()


def checked_blob(path,entry):
    require(type(entry)is dict and set(entry)=={'sha256','size_bytes'}and SHA.fullmatch(str(entry['sha256']))
        and type(entry['size_bytes'])is int and 0<entry['size_bytes']<=MAX_FILE,'RESUME_COMPARISON_FILE_BINDING')
    raw=private_bytes(path,entry['size_bytes'])
    require(len(raw)==entry['size_bytes']and hashlib.sha256(raw).hexdigest()==entry['sha256'],
        'RESUME_COMPARISON_CONTENT_HASH')
    return raw


def exact(left,right):
    """Decoded tensor/scalar byte equality, preserving signed zero and dtype."""
    import torch
    if isinstance(left,torch.Tensor):
        return (isinstance(right,torch.Tensor)and left.device.type==right.device.type=='cpu'
            and left.dtype==right.dtype and tuple(left.shape)==tuple(right.shape)
            and torch.equal(left.detach().contiguous().reshape(-1).view(torch.uint8),
                            right.detach().contiguous().reshape(-1).view(torch.uint8)))
    if type(left)is not type(right):return False
    if type(left)is dict:
        return left.keys()==right.keys()and all(exact(key,next(k for k in right if k==key))
            and exact(left[key],right[key])for key in left)
    if type(left)in {list,tuple}:return len(left)==len(right)and all(exact(a,b)for a,b in zip(left,right))
    if type(left)is float:return struct.pack('!d',left)==struct.pack('!d',right)
    return left==right


def _checkpoint(path,config,*,step,order_digest,reference=None):
    manifest_raw=private_bytes(path/'manifest.json',65536);manifest=json.loads(manifest_raw)
    require(manifest.get('schema_version')=='ltx-kubric-checkpoint-v1'and manifest.get('step')==step
        and all(manifest.get(k)==config[k]for k in ['config_digest','recipe_digest','dataset_digest','records_digest'])
        and manifest.get('sample_order_digest')==order_digest and manifest.get('resume_qualification')is False,
        'RESUME_COMPARISON_CHECKPOINT_BINDING')
    require(set(manifest.get('files',{}))=={'weights.safetensors','state.pt'},'RESUME_COMPARISON_CHECKPOINT_FILES')
    blobs={name:checked_blob(path/name,entry)for name,entry in manifest['files'].items()}
    if reference is not None:
        require(reference.get('step')==step and reference.get('manifest_sha256')==hashlib.sha256(manifest_raw).hexdigest()
            and reference.get('files')==manifest['files'],'RESUME_COMPARISON_CHECKPOINT_REFERENCE')
    return {'manifest':manifest,'manifest_sha256':hashlib.sha256(manifest_raw).hexdigest(),'blobs':blobs}


def _cache(path):
    value=read_json(path/'manifest.json');require(type(value)is dict and 1<=len(value)<=20,'RESUME_COMPARISON_CACHE')
    for name,entry in value.items():
        require(NAME.fullmatch(name)and name.endswith('.safetensors'),'RESUME_COMPARISON_CACHE_PATH')
        checked_blob(path/name,entry)
    return value


def validate_plan(path,expected_sha):
    require(type(expected_sha)is str and SHA.fullmatch(expected_sha),'RESUME_COMPARISON_TRUSTED_PLAN_REQUIRED')
    raw=private_bytes(path);require(hashlib.sha256(raw).hexdigest()==expected_sha,'RESUME_COMPARISON_PLAN_HASH')
    plan=json.loads(raw)
    require(plan.get('schema_version')==SCHEMA and type(plan.get('device'))is int
        and plan['device']in {0,4}
        and re.fullmatch(r'GPU-[a-f0-9-]{36}',str(plan.get('gpu_uuid')))
        and plan.get('comparator_sha256')==hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'RESUME_COMPARISON_PLAN_BINDING')
    require(re.fullmatch(r'[a-f0-9]{40}',str(plan.get('source_commit'))),'RESUME_COMPARISON_SOURCE_COMMIT')
    require(re.fullmatch(r'[a-f0-9]{40}',str(plan.get('base_revision'))),'RESUME_COMPARISON_BASE_REVISION')
    hostroot=plan.get('host_probe_root')
    require(type(hostroot)is str and Path(hostroot).is_absolute()and '..'not in Path(hostroot).parts
        and str(Path(hostroot))==hostroot,'RESUME_COMPARISON_HOST_ROOT')
    require(re.fullmatch(r'sha256:[a-f0-9]{64}',str(plan.get('image_digest')))
        and all(SHA.fullmatch(str(plan.get(k)))for k in ['executor_digest','engine_digest','source_manifest_digest']),
        'RESUME_COMPARISON_PLAN_PINS')
    profiles=plan.get('profiles');require(type(profiles)is list and 1<=len(profiles)<=5,'RESUME_COMPARISON_PROFILE_BOUNDS')
    names=[];identities=[]
    from ml.ltx_lab import campaign
    for profile in profiles:
        config=profile['config'];identities.append(profile['id'])
        require(NAME.fullmatch(profile['id'])and config['trial_id']in {'S02','S09','S15','S17','S18'}
            and config['steps']==4 and type(config.get('physical_device'))is int
            and config['physical_device']==plan['device']
            and packed(config.get('deterministic_policy'))==packed(campaign.DETERMINISTIC_POLICY)
            and config['config_digest']==digest({k:v for k,v in config.items()if k!='config_digest'}),
            'RESUME_COMPARISON_CONFIG_PLAN')
        operations=profile.get('operations');require(type(operations)is dict
            and set(operations)=={'fresh','interrupted','resumed'},'RESUME_COMPARISON_OPERATIONS')
        require(all(type(n)is str and NAME.fullmatch(n)for n in operations.values()),'RESUME_COMPARISON_OPERATION_PATH')
        names.extend(operations.values())
    require(len(names)==len(set(names))and len(identities)==len(set(identities)),
        'RESUME_COMPARISON_DISTINCT_OPERATIONS')
    require(plan.get('maximum_native_operations')==3*len(profiles)
        and plan.get('expected_new_updates')==8*len(profiles),'RESUME_COMPARISON_BUDGET')
    return plan


def inspect_operation(root,name,role,profile,plan):
    from ml.ltx_lab import campaign
    require(type(plan.get('device'))is int and plan['device']in {0,4},'RESUME_COMPARISON_DEVICE')
    directory=root/name;config_raw=private_bytes(directory/'inputs/config.json');config=json.loads(config_raw)
    require(config_raw==packed(profile['config']),'RESUME_COMPARISON_CONFIG_BYTES')
    records_raw=private_bytes(directory/'inputs/records.json');records=json.loads(records_raw)
    campaign.validate_run(config,records)
    intent_raw=private_bytes(directory/'inputs/intent.json');intent=json.loads(intent_raw);intent_sha=hashlib.sha256(intent_raw).hexdigest()
    require(all(intent.get(k)==plan[k]for k in ['image_digest','executor_digest','engine_digest','source_manifest_digest','gpu_uuid'])
        and type(intent.get('device'))is int and intent['device']==plan['device']==config['physical_device']
        and intent.get('config_digest')==config['config_digest']
        and intent.get('dataset_digest')==config['dataset_digest']and intent.get('trial_id')==config['trial_id']
        and intent.get('steps')==4 and intent.get('training_seed')==config['recipe']['training_seed']
        and intent.get('base_revision')==plan['base_revision']
        and intent.get('deterministic_policy')==config['deterministic_policy'],'RESUME_COMPARISON_INTENT_PINS')
    require(intent.get('stop_after_checkpoint')is(role=='interrupted')
        and intent.get('stop_after_checkpoint_step')==(2 if role=='interrupted'else None)
        and(role=='resumed'or intent.get('resume_checkpoint')is None and intent.get('resume_source_path')is None),
        'RESUME_COMPARISON_INTENT_ROLE')
    input_scope=read_json(directory/'inputs/dataset-input-scope.json')
    require(digest(input_scope)==intent.get('dataset_input_scope_digest')
        and input_scope.get('records_digest')==config['records_digest']
        and input_scope.get('expected_manifest_digest')==config['dataset_digest']
        and input_scope.get('test_records_opened')is False and input_scope.get('sealed_test_media_accessed')is False,
        'RESUME_COMPARISON_DATA_SCOPE')
    container=read_json(directory/'container.json');native=read_json(directory/'output/container-receipt.json')
    child=read_json(directory/'output/child-receipt.json')
    require(SHA.fullmatch(str(container.get('id')))and container.get('native_action_id')==intent['native_action_id']
        and native.get('intent_sha256')==child.get('intent_sha256')==intent_sha
        and all(native.get(k)is v for k,v in {'child_reaped':True,'forced_termination':False,
            'cuda_synchronized_before_exit':True,'mutex_held_through_cuda_drain':True}.items())
        and child.get('cuda_synchronized_before_exit')is True,'RESUME_COMPARISON_NATIVE_CUSTODY')
    cleanup=read_json(directory/'dataset-input-cleanup.json')
    require(cleanup.get('snapshot_removed')is True and cleanup.get('original_start_sent')is True
        and cleanup.get('original_drain_confirmed')is True and cleanup.get('native_action_id')==intent['native_action_id']
        and cleanup.get('input_scope_digest')==digest(input_scope),'RESUME_COMPARISON_SNAPSHOT_CLEANUP')
    order=digest(campaign.training_order(records,config['recipe'],4));training=directory/'output/training'
    cache=_cache(training/'cache')
    out={'intent':intent,'intent_sha256':intent_sha,'config_raw':config_raw,'records_raw':records_raw,
        'cache':cache,'native_action_id':intent['native_action_id'],'container_id':container['id']}
    if role=='interrupted':
        require(not(training/'result.json').exists()and not(training/'adapter_model.safetensors').exists()
            and not(directory/'receipt.json').exists(),'RESUME_COMPARISON_INTERRUPTED_NOT_COMPLETED')
        require(native.get('state')==child.get('state')=='failed'
            and child.get('error_class')=='InterruptedError'
            and child.get('error_code')=='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION','RESUME_COMPARISON_ACTUAL_INTERRUPTION')
        failed=read_json(directory/'failed.json');host=read_json(directory/'host-failure.json')
        require(failed.get('expected_checkpoint_interruption')is True and failed.get('child')==child
            and failed.get('native_action_id')==intent['native_action_id']
            and failed.get('drain_confirmed')is True and failed.get('prior_profile_restored')is True
            and host.get('native_action_id')==intent['native_action_id']and host.get('intent_sha256')==intent_sha
            and host.get('error_code')=='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION'
            and all(host.get(k)is True for k in ['start_sent','cuda_drain_confirmed','prior_profile_restored']),
            'RESUME_COMPARISON_INTERRUPTION_RESTORED')
        trigger_path=directory/'output/checkpoint-interruption.json';trigger=read_json(trigger_path)
        require(child.get('checkpoint_interruption_sha256')==file_sha(trigger_path)
            and trigger.get('schema_version')=='tulshe-ltx-campaign-probe-checkpoint-interruption-v1'
            and trigger.get('intent_sha256')==intent_sha and trigger.get('native_action_id')==intent['native_action_id']
            and trigger.get('config_digest')==config['config_digest']and trigger.get('step')==2
            and trigger.get('all_checkpoint_files_and_directories_fsynced')is True
            and trigger.get('trigger')=='next-engine-guard-after-committed-midpoint',
            'RESUME_COMPARISON_DURABLE_TRIGGER')
        require({p.name for p in(training/'checkpoints').iterdir()}=={'step-00002'},'RESUME_COMPARISON_MIDPOINT_ONLY')
        midpoint=_checkpoint(training/'checkpoints/step-00002',config,step=2,order_digest=order)
        expected={'step':2,'manifest_sha256':midpoint['manifest_sha256'],'files':midpoint['manifest']['files'],'sample_order_digest':order}
        require(trigger.get('checkpoint')==expected,'RESUME_COMPARISON_INTERRUPTED_CHECKPOINT')
        out.update(midpoint=midpoint,checkpoint_identity=expected,receipt_sha256=file_sha(directory/'failed.json'))
    else:
        receipt=read_json(directory/'receipt.json');result=read_json(training/'result.json')
        require(receipt.get('status')==native.get('state')==child.get('state')=='completed'
            and receipt.get('native_action_id')==intent['native_action_id']and receipt.get('intent_sha256')==intent_sha
            and receipt.get('result_sha256')==file_sha(training/'result.json')
            and all(receipt.get('custody',{}).get(k)is True for k in ['mutex_held_through_cuda_drain','drain_confirmed','prior_profile_restored']),
            'RESUME_COMPARISON_COMPLETED_CUSTODY')
        require(type(receipt.get('device'))is int
            and all(receipt.get(k)==intent.get(k)for k in ['image_digest','executor_digest','engine_digest',
            'base_revision','device','gpu_uuid','config_digest','dataset_digest','recipe_digest','matrix_digest','trial_id','steps']),
            'RESUME_COMPARISON_COMPLETED_RECEIPT_PINS')
        require(result.get('config_digest')==config['config_digest']and type(result.get('physical_device'))is int
            and result['physical_device']==plan['device']==config['physical_device']
            and result.get('physical_uuid')==plan['gpu_uuid']and result.get('deterministic_policy')==config['deterministic_policy'],
            'RESUME_COMPARISON_RESULT_PINS')
        observed=result['deterministic_runtime'];flags=set(config['deterministic_policy'])-{
            'schema_version','cublas_workspace_config','unmasked_attention','masked_attention'}
        require(all(type(observed.get(k))is type(config['deterministic_policy'][k])
                and observed.get(k)==config['deterministic_policy'][k]for k in flags)
            and observed.get('attention',{}).get('module_count',0)>0
            and observed['attention']['unmasked_labels']==observed['attention']['masked_labels']==['SDPA[MATH]'],
            'RESUME_COMPARISON_OBSERVED_DETERMINISM')
        t=result['training'];require(t['updates']==t['optimizer_steps']==4
            and t['new_updates']==(4 if role=='fresh'else 2)
            and len(t['losses'])==len(t['grad_norms'])==4
            and all(type(x)is float and math.isfinite(x)for x in t['losses'])
            and all(type(x)is float and math.isfinite(x)and x>0 for x in t['grad_norms']),
            'RESUME_COMPARISON_UPDATE_COUNTS')
        require(type(t.get('adapter_delta_l2'))is float and math.isfinite(t['adapter_delta_l2'])and t['adapter_delta_l2']>0
            and type(t.get('trainable_parameters'))is int and t['trainable_parameters']>0
            and t.get('sample_order_digest')==order,'RESUME_COMPARISON_REAL_UPDATE_EVIDENCE')
        qualification=receipt.get('qualification',{})
        require(qualification.get('all_finite')is True and qualification.get('adapter_sha256')==result['adapter_sha256']
            and all(packed(qualification.get(k))==packed(t[k])for k in ['updates','new_updates','grad_norms',
                'trainable_parameters','adapter_delta_l2']),'RESUME_COMPARISON_UPDATE_RECEIPT_BINDING')
        final=result['final_checkpoint'];require(final['path']=='step-00004','RESUME_COMPARISON_FINAL_PATH')
        checkpoint=_checkpoint(training/'checkpoints/step-00004',config,step=4,order_digest=order,reference=final)
        adapter=private_bytes(training/'adapter_model.safetensors',MAX_FILE)
        require(hashlib.sha256(adapter).hexdigest()==result['adapter_sha256'],'RESUME_COMPARISON_ADAPTER_HASH')
        out.update(result=result,final=checkpoint,adapter_blob=adapter,receipt_sha256=file_sha(directory/'receipt.json'))
        if role=='fresh':
            require(result.get('resumed_from')is None,'RESUME_COMPARISON_FRESH_NOT_RESUMED')
            out['midpoint']=_checkpoint(training/'checkpoints/step-00002',config,step=2,order_digest=order)
    return out


def _decode(checkpoint):
    import torch
    from safetensors.torch import load as load_safe
    require(not torch.cuda.is_initialized(),'RESUME_COMPARISON_CPU_ONLY')
    state=torch.load(io.BytesIO(checkpoint['blobs']['state.pt']),map_location='cpu',weights_only=True)
    weights=load_safe(checkpoint['blobs']['weights.safetensors'])
    require(type(state)is dict and set(state)=={'optimizer','cpu_rng','cuda_rng','step','losses','grad_norms'}
        and state['step']==checkpoint['manifest']['step']and len(state['losses'])==len(state['grad_norms'])==state['step']
        and bool(state['optimizer'].get('state'))
        and all(isinstance(state[k],torch.Tensor)and state[k].dtype==torch.uint8
            and state[k].device.type=='cpu'and state[k].numel()>0 for k in ['cpu_rng','cuda_rng'])
        and type(weights)is dict and bool(weights)
        and all(isinstance(t,torch.Tensor)and t.device.type=='cpu'and bool(torch.isfinite(t).all())for t in weights.values()),
        'RESUME_COMPARISON_FULL_STATE')
    return state,weights


def compare(root,plan_path,expected_plan_sha256,profile_id):
    plan=validate_plan(plan_path,expected_plan_sha256);root=Path(root)
    require(root.is_absolute()and root.resolve()==root and root.is_dir(),'RESUME_COMPARISON_ROOT')
    matches=[p for p in plan['profiles']if p['id']==profile_id];require(len(matches)==1,'RESUME_COMPARISON_PROFILE')
    profile=matches[0];arms={role:inspect_operation(root,name,role,profile,plan)for role,name in profile['operations'].items()}
    require(len({a['native_action_id']for a in arms.values()})==len({a['container_id']for a in arms.values()})==3,
        'RESUME_COMPARISON_DISTINCT_NATIVE_IDENTITIES')
    fresh,interrupted,resumed=(arms[k]for k in ['fresh','interrupted','resumed'])
    require(resumed['intent']['resume_checkpoint']==interrupted['checkpoint_identity']
        and resumed['intent']['resume_source_path']==str(Path(plan['host_probe_root'])/
            profile['operations']['interrupted']/'output/training/checkpoints/step-00002')
        and resumed['result']['resumed_from']=={'step':2,'manifest_sha256':interrupted['midpoint']['manifest_sha256']},
        'RESUME_COMPARISON_RESUMED_FROM_INTERRUPTED')
    require(fresh['config_raw']==interrupted['config_raw']==resumed['config_raw']
        and fresh['records_raw']==interrupted['records_raw']==resumed['records_raw'],'RESUME_COMPARISON_IDENTICAL_INPUT_BYTES')
    # No tensor payload is deserialized until every arm's metadata and hashes
    # have passed. Byte buffers prevent path replacement after hashing.
    import torch
    from safetensors.torch import load as load_safe
    require(not torch.cuda.is_initialized(),'RESUME_COMPARISON_CPU_ONLY')
    fm,fw=_decode(fresh['midpoint']);im,iw=_decode(interrupted['midpoint'])
    ff,ffw=_decode(fresh['final']);rf,rfw=_decode(resumed['final'])
    ft,rt=fresh['result']['training'],resumed['result']['training']
    checks={'midpoint_weights':exact(fw,iw),'midpoint_all_state':exact(fm,im),
        'final_weights':exact(ffw,rfw),'final_optimizer':exact(ff['optimizer'],rf['optimizer']),
        'final_cpu_rng':exact(ff['cpu_rng'],rf['cpu_rng']),'final_cuda_rng':exact(ff['cuda_rng'],rf['cuda_rng']),
        'final_all_state':exact(ff,rf),'loss_history':exact(ft['losses'],rt['losses']),
        'gradient_history':exact(ft['grad_norms'],rt['grad_norms']),
        'checkpoint_histories_bound':exact(ff['losses'],ft['losses'])and exact(rf['losses'],rt['losses'])
            and exact(ff['grad_norms'],ft['grad_norms'])and exact(rf['grad_norms'],rt['grad_norms'])
            and exact(fm['losses'],ft['losses'][:2])and exact(fm['grad_norms'],ft['grad_norms'][:2]),
        'cache_maps':fresh['cache']==interrupted['cache']==resumed['cache'],
        'sigma_suffix':len(ft['sigmas_for_new_updates'])==4 and len(rt['sigmas_for_new_updates'])==2
            and exact(ft['sigmas_for_new_updates'][2:],rt['sigmas_for_new_updates']),
        'caption_suffix':len(ft['captions_retained_for_new_updates'])==4 and len(rt['captions_retained_for_new_updates'])==2
            and exact(ft['captions_retained_for_new_updates'][2:],rt['captions_retained_for_new_updates']),
        'adapter_matches_final_weights':exact(load_safe(fresh['adapter_blob']),ffw)
            and exact(load_safe(resumed['adapter_blob']),rfw),
        'cuda_not_initialized':not torch.cuda.is_initialized()}
    if profile['config']['trial_id']=='S17':
        checks['empty_caption_control_exercised']=ft['captions_retained_for_new_updates'][0]is False
    return {'schema_version':'ltx-broader-interrupted-resume-comparison-v1','profile_id':profile_id,
        'plan_sha256':expected_plan_sha256,'checks':checks,'passed':all(checks.values()),
        'serialization_diagnostics':{'adapter_file_sha256_equal':
            fresh['result']['adapter_sha256']==resumed['result']['adapter_sha256']},
        'source_commit':plan['source_commit'],
        'receipt_sha256':{role:arm['receipt_sha256']for role,arm in arms.items()},
        'intent_sha256':{role:arm['intent_sha256']for role,arm in arms.items()},
        'interrupted_midpoint_manifest_sha256':interrupted['midpoint']['manifest_sha256'],
        'physical_device':plan['device'],'training_seed':profile['config']['recipe']['training_seed'],
        'quality_qualified':False,'main_app_resume_qualified':False,'techniques_completed':False,
        'scope':'Declared cooperative interruption after a flushed midpoint; exact decoded CPU-state comparison only. No crash or power-loss recovery claim.'}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--expected-plan-sha256',required=True);parser.add_argument('--profile',required=True)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args(argv);os.umask(0o077)
    try:result=compare(args.root,args.plan,args.expected_plan_sha256,args.profile)
    except Exception as error:
        text=str(error);code=text if re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',text)else'RESUME_COMPARISON_INVALID_EVIDENCE'
        result={'schema_version':'ltx-broader-interrupted-resume-comparison-v1','passed':False,
            'error_code':code,'quality_qualified':False,'main_app_resume_qualified':False,'techniques_completed':False}
    raw=packed(result)
    if args.output is not None:
        require(args.output.is_absolute()and args.output.resolve()==args.output
            and args.output.parent.is_dir()and args.output.parent.stat().st_uid==os.getuid()
            and not args.output.parent.stat().st_mode&0o077,'RESUME_COMPARISON_OUTPUT_SCOPE')
        fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        fd=os.open(args.output.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    print(raw.decode());return 0 if result['passed']else 2


if __name__=='__main__':raise SystemExit(main())
