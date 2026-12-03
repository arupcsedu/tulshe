"""Immutable optimizer-boundary checkpoints using JSON and safetensors only.

Imports are lazy. No checkpoint includes examples, prompts, model code or pickle.
Every stored tensor, state key and dependency is validated before restore changes
the caller's parameters, optimizer, scheduler or process RNG.
"""
from __future__ import annotations
import hashlib,json,math,os,random,re,shutil,tempfile
from pathlib import Path

MAX_BYTES=512*1024*1024
MAX_MANIFEST=2*1024*1024
VERSION='1.0.0'
DIGEST_FIELDS=('dataset_digest','base_checkpoint_digest','tokenizer_digest','template_digest','runtime_image_digest','kernel_profile_digest')
FORBIDDEN={'train','evaluation','examples','samples','text','prompt','corpus','content','messages','input_ids','token_ids','labels','answers'}
NAME=re.compile(r'[A-Za-z0-9_.:-]{1,256}')

class CheckpointError(ValueError):
    def __init__(self,code,message):self.code=code;super().__init__(message)
def require(value,message,code='CHECKPOINT_INVALID'):
    if not value:raise CheckpointError(code,message)
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()
def _libraries():
    import torch,numpy
    from safetensors.torch import load_file,save_file
    return torch,numpy,load_file,save_file
def _pairs(items):
    value={}
    for key,item in items:
        require(key not in value,'Duplicate checkpoint metadata key.');value[key]=item
    return value
def _json(value,depth=0):
    require(depth<=10,'Checkpoint metadata nesting exceeds its bound.')
    if value is None or type(value)in(bool,int):return value
    if type(value)is float:
        require(math.isfinite(value),'Nonfinite checkpoint metadata.');return value
    if isinstance(value,str):
        require(len(value)<=512,'Checkpoint metadata string exceeds its bound.');return value
    if isinstance(value,(tuple,list)):
        require(len(value)<=4096,'Checkpoint metadata list exceeds its bound.');return [_json(v,depth+1)for v in value]
    require(isinstance(value,dict)and len(value)<=4096,'Only primitive checkpoint metadata is allowed.')
    require(all(isinstance(k,str)and NAME.fullmatch(k)for k in value),'Invalid checkpoint metadata key.')
    return {k:_json(v,depth+1)for k,v in value.items()}
def validate_config(config):
    require(isinstance(config,dict),'An exact checkpoint configuration is required.')
    clean=_json(config)
    for key in DIGEST_FIELDS:
        value=clean.get(key)
        pattern=r'sha256:[a-f0-9]{64}'if key=='runtime_image_digest'else r'[a-f0-9]{64}'
        require(isinstance(value,str)and re.fullmatch(pattern,value),'Every dataset/base/tokenizer/template/runtime/kernel pin is required.')
    def visit(value):
        if isinstance(value,dict):
            require(not FORBIDDEN.intersection(value),'Raw training content is forbidden in checkpoint configuration.')
            for item in value.values():visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
        elif isinstance(value,str):
            require(re.fullmatch(r'[A-Za-z0-9_./:+@=,-]{0,512}',value)is not None,'Configuration strings must be identifiers or digests, never raw text.')
    visit(clean);require(len(packed(clean))<=65536,'Checkpoint configuration exceeds its bound.');return clean
def validate_sampler(state):
    require(isinstance(state,dict)and set(state)=={'permutation','cursor','epoch','global_step','accumulation_steps'},'Exact sampler state is required.')
    value=_json(state);order=value['permutation'];n=len(order)if isinstance(order,list)else 0
    require(0<n<=4096 and all(type(i)is int for i in order)and sorted(order)==list(range(n)),'Sampler permutation is invalid.')
    require(type(value['cursor'])is int and 0<=value['cursor']<=n,'Sampler cursor is invalid.')
    require(all(type(value[k])is int and 0<=value[k]<=1000000000 for k in('epoch','global_step')),'Sampler counters are invalid.')
    require(type(value['accumulation_steps'])is int and value['accumulation_steps']==0,'Checkpoint only at a completed optimizer boundary.')
    return value
def _params(params):
    require(isinstance(params,dict)and 0<len(params)<=2048 and all(isinstance(k,str)and NAME.fullmatch(k)for k in params),'Exact named adapter tensors are required.')
    require(len({id(v)for v in params.values()})==len(params),'Duplicate adapter parameter identities.')
    return dict(sorted(params.items()))
def _tensor(value,torch):
    require(torch.is_tensor(value)and value.layout==torch.strided and not value.is_complex(),'Only dense primitive checkpoint tensors are allowed.')
    require(value.numel()>0 and bool(torch.isfinite(value).all()),'Empty or nonfinite checkpoint tensor.')
    return value.detach().to('cpu').contiguous().clone()
def _optimizer(optimizer,params):
    require(type(optimizer).__module__=='torch.optim.adamw'and type(optimizer).__name__=='AdamW','Only reviewed AdamW optimizer state is supported.')
    identities={id(v):k for k,v in params.items()};groups=[];seen=[]
    for group in optimizer.param_groups:
        require(set(group)<={'params','lr','betas','eps','weight_decay','amsgrad','maximize','foreach','capturable','differentiable','fused','initial_lr','decoupled_weight_decay'},'Unexpected optimizer option keys.')
        names=[]
        for parameter in group['params']:
            require(id(parameter)in identities,'Optimizer contains an unapproved base parameter.');names.append(identities[id(parameter)])
        seen.extend(names);groups.append({'names':names,'options':_json({k:v for k,v in group.items()if k!='params'})})
    require(len(seen)==len(set(seen))and set(seen)==set(params),'Optimizer parameters differ from the adapter allowlist.')
    require(len(groups)<=32,'Too many optimizer parameter groups.');return groups
def _scheduler(scheduler):
    require(type(scheduler).__module__=='torch.optim.lr_scheduler'and type(scheduler).__name__ in {'LambdaLR','ConstantLR'},'Only a reviewed fixed scheduler is supported.')
    state=_json(scheduler.state_dict())
    if 'lr_lambdas'in state:require(all(v is None for v in state['lr_lambdas']),'Scheduler callable objects are not serialized.')
    return {'class':type(scheduler).__name__,'state':state}
def _same_types(value,reference):
    if type(value)is not type(reference):return False
    if isinstance(value,dict):return set(value)==set(reference)and all(_same_types(value[k],reference[k])for k in value)
    if isinstance(value,list):return len(value)==len(reference)and all(_same_types(v,r)for v,r in zip(value,reference))
    return True
def _rng(torch,np,tensors,extra):
    tensors['rng.cpu']=_tensor(torch.get_rng_state(),torch)
    cuda=torch.cuda.is_initialized();count=torch.cuda.device_count()if cuda else 0
    if cuda:
        for index,state in enumerate(torch.cuda.get_rng_state_all()):tensors[f'rng.cuda.{index}']=_tensor(state,torch)
    numpy_state=np.random.get_state();require(numpy_state[0]=='MT19937','Only the reviewed NumPy MT19937 process RNG is supported.')
    tensors['rng.numpy']=_tensor(torch.from_numpy(numpy_state[1].astype('int64')),torch)
    owned={}
    for index,(name,generator)in enumerate(sorted((extra or {}).items())):
        require(NAME.fullmatch(name)is not None,'Invalid owned RNG identity.')
        key=f'rng.owned.{index}';tensors[key]=_tensor(generator.get_state(),torch);owned[name]={'device':str(generator.device),'tensor':key}
    return {'python':_json(random.getstate()),'numpy':{'algorithm':numpy_state[0],'position':int(numpy_state[2]),'has_gauss':int(numpy_state[3]),'cached_gaussian':float(numpy_state[4])},'cuda_devices':count,'owned':owned}
def _write(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
def _fsync(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def _bound(value):
    require(type(value)is int and 0<value<=MAX_BYTES,'Checkpoint byte cap must be between1 and512MiB.');return value

def save(root,*,adapter_params,optimizer,scheduler,sampler_state,config,extra_rng_generators=None,max_bytes=MAX_BYTES):
    """Commit one immutable directory; manifest.json is its final commit marker."""
    maximum=_bound(max_bytes);params=_params(adapter_params);config=validate_config(config);sampler=validate_sampler(sampler_state)
    torch,np,_,save_file=_libraries();groups=_optimizer(optimizer,params);schedule=_scheduler(scheduler);tensors={};adapters=[];states={}
    for index,(name,parameter)in enumerate(params.items()):
        value=_tensor(parameter,torch);require(value.is_floating_point(),'Adapter parameters must be floating point.')
        key=f'adapter.{index}';tensors[key]=value;adapters.append({'name':name,'tensor':key,'shape':list(value.shape),'dtype':str(value.dtype)})
        state=optimizer.state.get(parameter,{})
        require(not state or set(state)==({'step','exp_avg','exp_avg_sq','max_exp_avg_sq'}if any(g['options'].get('amsgrad')and name in g['names']for g in groups)else{'step','exp_avg','exp_avg_sq'}),'Unexpected AdamW state keys.')
        states[name]={}
        for state_key,item in sorted(state.items()):
            key=f'optimizer.{index}.{state_key}';tensors[key]=_tensor(item,torch);states[name][state_key]=key
    rng=_rng(torch,np,tensors,extra_rng_generators)
    require(len(tensors)<=8192 and sum(v.numel()*v.element_size()for v in tensors.values())<=maximum,'Checkpoint tensors exceed their byte cap.')
    root=Path(root);require(root.is_absolute(),'Checkpoint root must be an absolute owned directory.')
    require(not root.is_symlink(),'Checkpoint root cannot be a symlink.');root.mkdir(parents=True,exist_ok=True,mode=0o700)
    require(root.stat().st_uid==os.getuid(),'Checkpoint root must belong to the runtime owner.')
    temporary=Path(tempfile.mkdtemp(prefix='.checkpoint-',dir=root));temporary.chmod(0o700)
    try:
        tensor_path=temporary/'state.safetensors';save_file(tensors,str(tensor_path));tensor_path.chmod(0o600)
        require(0<tensor_path.stat().st_size<=maximum,'Serialized checkpoint exceeds its byte cap.')
        with tensor_path.open('rb')as stream:os.fsync(stream.fileno());sha=hashlib.file_digest(stream,'sha256').hexdigest()
        manifest={'schema_version':VERSION,'config':config,'config_digest':digest(config),'adapter_spec':adapters,
            'optimizer':{'class':'AdamW','groups':groups,'states':states},'scheduler':schedule,'sampler_state':sampler,'rng':rng,
            'tensor_file':'state.safetensors','tensor_sha256':sha,'tensor_bytes':tensor_path.stat().st_size,
            'tensor_specs':{k:{'shape':list(v.shape),'dtype':str(v.dtype)}for k,v in tensors.items()}}
        manifest['checkpoint_digest']=digest(manifest);raw=packed(manifest)+b'\n';require(len(raw)<=MAX_MANIFEST,'Checkpoint manifest exceeds its byte cap.')
        _write(temporary/'manifest.json',raw);_fsync(temporary)
        target=root/f"checkpoint-{sampler['global_step']:08d}-{manifest['checkpoint_digest'][:20]}"
        if target.exists():
            require(not target.is_symlink()and(target/'manifest.json').read_bytes()==raw,'An immutable checkpoint already has different bytes.')
            with(target/'state.safetensors').open('rb')as stream:require(hashlib.file_digest(stream,'sha256').hexdigest()==sha,'The prior immutable checkpoint changed.')
        else:os.rename(temporary,target);_fsync(root)
        return {'checkpoint_path':str(target),'manifest_path':str(target/'manifest.json'),'tensor_sha256':sha,'checkpoint_digest':manifest['checkpoint_digest'],'global_step':sampler['global_step']}
    finally:
        if temporary.exists():shutil.rmtree(temporary)

def _read(path,maximum):
    path=Path(path)
    if path.name=='manifest.json':path=path.parent
    require(path.is_absolute()and path.is_dir()and not path.is_symlink(),'An owned immutable checkpoint directory is required.')
    require({p.name for p in path.iterdir()}=={'manifest.json','state.safetensors'},'Checkpoint directory has unbound files.')
    for name,bound in(('manifest.json',MAX_MANIFEST),('state.safetensors',maximum)):
        file=path/name;require(not file.is_symlink()and file.is_file()and file.stat().st_uid==os.getuid()and 0<file.stat().st_size<=bound,'Checkpoint file is unavailable or outside its byte/owner bound.')
    raw=(path/'manifest.json').read_bytes()
    try:value=json.loads(raw,object_pairs_hook=_pairs,parse_constant=lambda _:(_ for _ in()).throw(ValueError()))
    except (ValueError,UnicodeError):raise CheckpointError('CHECKPOINT_INVALID','Checkpoint metadata is invalid.')from None
    fields={'schema_version','config','config_digest','adapter_spec','optimizer','scheduler','sampler_state','rng','tensor_file','tensor_sha256','tensor_bytes','tensor_specs','checkpoint_digest'}
    require(isinstance(value,dict)and set(value)==fields and value['schema_version']==VERSION,'Checkpoint manifest schema changed.')
    require(value['checkpoint_digest']==digest({k:v for k,v in value.items()if k!='checkpoint_digest'}),'Checkpoint manifest checksum changed.')
    require(value['tensor_file']=='state.safetensors'and type(value['tensor_bytes'])is int and value['tensor_bytes']==(path/'state.safetensors').stat().st_size,'Checkpoint tensor binding changed.')
    with(path/'state.safetensors').open('rb')as stream:require(hashlib.file_digest(stream,'sha256').hexdigest()==value['tensor_sha256'],'Checkpoint tensor checksum changed.')
    return path,value
def _tuples(value):return tuple(_tuples(v)for v in value)if isinstance(value,list)else value

def restore(path,*,adapter_params,optimizer,scheduler,config,extra_rng_generators=None,max_bytes=MAX_BYTES):
    """Validate the entire closure, then restore parameters and all RNG last."""
    path,m=_read(path,_bound(max_bytes));params=_params(adapter_params);expected=validate_config(config)
    require(m['config']==expected and m['config_digest']==digest(expected),'Resume requires identical dataset/base/runtime/kernel/training configuration.','RESUME_MISMATCH')
    sampler=validate_sampler(m['sampler_state']);torch,np,load_file,_=_libraries();groups=_optimizer(optimizer,params);schedule=_scheduler(scheduler)
    require(m['optimizer']['class']=='AdamW'and len(m['optimizer']['groups'])==len(groups),'Optimizer type or groups changed.')
    for accepted,current in zip(m['optimizer']['groups'],groups):
        require(set(accepted)=={'names','options'}and accepted['names']==current['names'],'Optimizer name mapping changed.')
        require({k:v for k,v in accepted['options'].items()if k!='lr'}=={k:v for k,v in current['options'].items()if k!='lr'},'Optimizer configuration changed.')
        require(type(accepted['options'].get('lr'))in(int,float)and math.isfinite(accepted['options']['lr'])and accepted['options']['lr']>=0,'Invalid restored learning rate.')
    require(m['scheduler']['class']==schedule['class']and set(m['scheduler']['state'])==set(schedule['state']),'Scheduler schema changed.')
    _json(m['scheduler']['state'])
    require(_same_types(m['scheduler']['state'],schedule['state']),'Scheduler state types changed.')
    accepted_schedule=m['scheduler']['state']
    require(all(accepted_schedule[k]==v for k,v in schedule['state'].items()if k not in{'last_epoch','_step_count','_last_lr'}),'Scheduler configuration changed.')
    require(type(accepted_schedule.get('last_epoch'))is int and 0<=accepted_schedule['last_epoch']<=sampler['global_step'],'Scheduler cursor changed.')
    if '_step_count'in accepted_schedule:require(type(accepted_schedule['_step_count'])is int and 0<=accepted_schedule['_step_count']<=sampler['global_step']+1,'Scheduler step counter changed.')
    if '_last_lr'in accepted_schedule:require(accepted_schedule['_last_lr']==[g['options']['lr']for g in m['optimizer']['groups']],'Optimizer and scheduler learning rates disagree.')
    if 'lr_lambdas'in m['scheduler']['state']:require(all(v is None for v in m['scheduler']['state']['lr_lambdas']),'Unsafe scheduler state.')
    tensors=load_file(str(path/'state.safetensors'),device='cpu');require(set(tensors)==set(m['tensor_specs']),'Checkpoint tensor key closure changed.')
    require(sum(v.numel()*v.element_size()for v in tensors.values())<=max_bytes,'Loaded tensors exceed their byte cap.')
    for key,value in tensors.items():
        _tensor(value,torch);require(m['tensor_specs'][key]=={'shape':list(value.shape),'dtype':str(value.dtype)},'Checkpoint tensor shape/dtype changed.')
    require(len(m['adapter_spec'])==len(params),'Adapter key closure changed.')
    names=[];used=set()
    for index,(spec,(name,parameter))in enumerate(zip(m['adapter_spec'],params.items())):
        require(set(spec)=={'name','tensor','shape','dtype'}and spec['name']==name and spec['tensor']==f'adapter.{index}'and spec['tensor']in tensors,'Adapter name mapping changed.')
        require(spec['shape']==list(parameter.shape)and spec['dtype']==str(parameter.dtype)and tensors[spec['tensor']].is_floating_point(),'Adapter geometry or dtype changed.')
        require(list(tensors[spec['tensor']].shape)==spec['shape']and str(tensors[spec['tensor']].dtype)==spec['dtype'],'Adapter tensor differs from its declared geometry.')
        names.append(name);used.add(spec['tensor'])
    require(set(m['optimizer']['states'])==set(names),'Optimizer state names changed.')
    state_ids=optimizer.state_dict()['param_groups'];ids={}
    for group,wire in zip(groups,state_ids):ids.update(zip(group['names'],wire['params']))
    restored_state={}
    for index,name in enumerate(names):
        entries=m['optimizer']['states'][name]
        amsgrad=any(g['options'].get('amsgrad')and name in g['names']for g in groups)
        require(not entries or set(entries)==({'step','exp_avg','exp_avg_sq','max_exp_avg_sq'}if amsgrad else{'step','exp_avg','exp_avg_sq'}),'AdamW state closure changed.')
        restored_state[ids[name]]={}
        for key,tensor_key in entries.items():
            require(tensor_key==f'optimizer.{index}.{key}'and tensor_key in tensors,'Missing or aliased optimizer tensor.');value=tensors[tensor_key];used.add(tensor_key)
            require(list(value.shape)==([]if key=='step'else list(params[name].shape)),'AdamW state geometry changed.')
            if key=='step':require(value.numel()==1 and float(value.item())>=0 and float(value.item()).is_integer(),'Invalid optimizer step.')
            else:require(value.is_floating_point()and value.dtype==params[name].dtype,'AdamW moment dtype changed.')
            restored_state[ids[name]][key]=value
    rng=m['rng'];require(isinstance(rng,dict)and set(rng)=={'python','numpy','cuda_devices','owned'},'RNG schema changed.')
    python_state=_tuples(rng['python'])
    try:random.Random().setstate(python_state)
    except (ValueError,TypeError):raise CheckpointError('CHECKPOINT_INVALID','Python RNG state is invalid.')from None
    owned=extra_rng_generators or {};require(isinstance(rng['owned'],dict)and set(owned)==set(rng['owned']),'Owned RNG identities changed.')
    count=torch.cuda.device_count()if torch.cuda.is_initialized()else 0
    require(type(rng['cuda_devices'])is int and rng['cuda_devices']==count,'Visible CUDA RNG devices changed.')
    def check_rng(key,device):
        require(key in tensors and tensors[key].dtype==torch.uint8 and tensors[key].ndim==1,'Invalid Torch RNG tensor.')
        try:torch.Generator(device=device).set_state(tensors[key])
        except (ValueError,RuntimeError):raise CheckpointError('CHECKPOINT_INVALID','Torch RNG state is invalid.')from None
        used.add(key)
    check_rng('rng.cpu','cpu')
    for index in range(count):check_rng(f'rng.cuda.{index}',f'cuda:{index}')
    for index,(name,generator)in enumerate(sorted(owned.items())):
        spec=rng['owned'][name];require(set(spec)=={'device','tensor'}and spec['device']==str(generator.device)and spec['tensor']==f'rng.owned.{index}','Owned RNG device or tensor mapping changed.');check_rng(spec['tensor'],str(generator.device))
    require('rng.numpy'in tensors and tensors['rng.numpy'].dtype==torch.int64 and list(tensors['rng.numpy'].shape)==[624],'NumPy RNG state shape/dtype changed.');used.add('rng.numpy')
    numpy_values=tensors['rng.numpy'].numpy();require(bool(((numpy_values>=0)&(numpy_values<=4294967295)).all()),'NumPy RNG key range changed.')
    n=rng['numpy'];require(set(n)=={'algorithm','position','has_gauss','cached_gaussian'}and n['algorithm']=='MT19937'and type(n['position'])is int and 0<=n['position']<=624 and type(n['has_gauss'])is int and n['has_gauss']in(0,1)and type(n['cached_gaussian'])in(int,float)and math.isfinite(n['cached_gaussian']),'NumPy RNG metadata changed.')
    numpy_state=(n['algorithm'],numpy_values.astype('uint32'),n['position'],n['has_gauss'],n['cached_gaussian'])
    try:np.random.RandomState().set_state(numpy_state)
    except (ValueError,TypeError):raise CheckpointError('CHECKPOINT_INVALID','NumPy RNG state is invalid.')from None
    require(used==set(tensors),'Checkpoint has tensors outside its closed state schema.')
    # All primitive values, tensors, dependencies and mappings passed. No model
    # or global RNG has changed before this commit boundary.
    wire_groups=[]
    for accepted,wire in zip(m['optimizer']['groups'],state_ids):wire_groups.append({**accepted['options'],'params':wire['params']})
    with torch.no_grad():
        for spec,(name,parameter)in zip(m['adapter_spec'],params.items()):parameter.copy_(tensors[spec['tensor']].to(device=parameter.device,dtype=parameter.dtype))
    optimizer.load_state_dict({'state':restored_state,'param_groups':wire_groups});scheduler.load_state_dict(m['scheduler']['state'])
    random.setstate(python_state);np.random.set_state(numpy_state);torch.set_rng_state(tensors['rng.cpu'])
    if count:torch.cuda.set_rng_state_all([tensors[f'rng.cuda.{index}']for index in range(count)])
    for name,generator in owned.items():generator.set_state(tensors[rng['owned'][name]['tensor']])
    return sampler
