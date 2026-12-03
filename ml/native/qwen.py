"""Exact Qwen3.5-9B BF16/manual-LoRA experiment and scoped serving primitives.

Only the reviewed sixteen full-attention q/v modules are trainable. No remote
code, quantized substitute, vision input, MTP adapter or automatic retry exists.
Module import performs no model import, allocation, filesystem or device action.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib,json,math,os,random,re,struct,time
from pathlib import Path
from .profiles import NativeError,require,digest,file_sha,dataset_digest,profile,verify_base

PROFILE='qwen35-9b-lora'
MODEL='Qwen/Qwen3.5-9B'
REVISION='c202236235762e1c871ad0ccb60c8ee5ba337b9a'
BASE_DIGEST='36b89a9886d94351c29c1c82a0c2c393b1b8837c848a3f63d9a4c10635ab05d5'
SPEC={'id':PROFILE,'model_id':MODEL,'revision':REVISION,'base_checkpoint_digest':BASE_DIGEST,'kind':'qwen'}
LAYERS=(3,7,11,15,19,23,27,31)
TARGETS=tuple(f'model.language_model.layers.{layer}.self_attn.{leaf}'for layer in LAYERS for leaf in('q_proj','v_proj'))
KERNEL='qwen35-eager-torch-deltanet-v1'
MAX_ADAPTER=64*1024*1024
MAX_TOKENS=128

def make_fixture():
    """Original CC0 strings only; the controller adds signed dataset authority."""
    return {'schema_version':'1.0.0','dataset_id':'qwen35-original-cc0-v1','license':'CC0-1.0','purpose':'training',
        'training_kind':'adapter-training-mechanics','rights_approved':True,'consent_required':False,'synthetic':True,
        'workspace_namespace':'public-synthetic','production_data':False,
        'train':[{'id':'train-a','text':'The original project marker is tulip. A careful answer keeps the marker tulip.'},
                 {'id':'train-b','text':'The original studio color is amber. The short color answer is amber.'},
                 {'id':'train-c','text':'The original workshop opens on Tuesday. Its opening day is Tuesday.'},
                 {'id':'train-d','text':'The original garden has seven gates. The number of gates is seven.'}],
        'evaluation':[{'id':'eval-a','text':'The original archive marker is cedar. A careful answer keeps the marker cedar.'},
                      {'id':'eval-b','text':'The original library color is violet. The short color answer is violet.'}]}

def validate_dataset(dataset):
    require(isinstance(dataset,dict)and dataset.get('schema_version')=='1.0.0'and dataset.get('purpose')=='training'and
        dataset.get('rights_approved')is True and dataset.get('synthetic')is True and dataset.get('production_data')is False and
        dataset.get('license')=='CC0-1.0'and dataset.get('consent_required')is False,'DATASET_RIGHTS')
    require(all(isinstance(dataset.get(k),str)and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',dataset[k])for k in('dataset_id','workspace_namespace')),'DATASET_SCOPE')
    require(isinstance(dataset.get('dataset_digest'),str)and dataset['dataset_digest']==dataset_digest(dataset),'DATASET_DIGEST')
    ids=set();texts=set()
    for split in('train','evaluation'):
        rows=dataset.get(split);require(isinstance(rows,list)and 1<=len(rows)<=32,'DATASET_SPLITS')
        for row in rows:
            require(isinstance(row,dict)and set(row)=={'id','text'}and isinstance(row['id'],str)and
                re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',row['id'])and row['id']not in ids,'DATASET_RECORD')
            text=row['text'];require(isinstance(text,str)and 1<=len(text.encode())<=2048 and text.isascii()and
                all(c in'\n\r\t'or 32<=ord(c)<127 for c in text),'DATASET_TEXT_LIMIT')
            tokenized=tuple(re.findall(r'\w+|[^\w\s]',text.lower()));require(tokenized and tokenized not in texts,'DATASET_SPLIT_LEAKAGE')
            ids.add(row['id']);texts.add(tokenized)
    return dataset

def _budget(steps,rank,seed,maximum):
    require(type(steps)is int and 0<=steps<=4 and type(rank)is int and rank==2 and type(seed)is int and seed==42,'TRAINING_LIMIT')
    require(type(maximum)in(int,float)and math.isfinite(maximum)and 0<maximum<=600,'WALL_LIMIT')
def _runtime():
    value=os.getenv('TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST','')
    require(re.fullmatch(r'sha256:[a-f0-9]{64}',value),'RUNTIME_PIN');return value
def _guard(start,maximum,cancelled):
    if cancelled():raise InterruptedError('Native adapter operation cancelled.')
    if time.monotonic()-start>=maximum:raise NativeError('NATIVE_WALL_LIMIT')
def _write(path,value):
    from .checkpoint import _write as write
    write(Path(path),json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n')

def _seed(seed):
    import torch,numpy as np
    random.seed(seed);np.random.seed(seed);torch.manual_seed(seed);torch.cuda.manual_seed_all(seed)
    torch.use_deterministic_algorithms(True);torch.backends.cudnn.benchmark=False;torch.backends.cudnn.deterministic=True
    torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False

@contextmanager
def _evaluation_rng(seed=98765):
    import torch,numpy as np
    python=random.getstate();numpy=np.random.get_state();cpu=torch.get_rng_state();cuda=torch.cuda.get_rng_state_all()
    try:_seed(seed);yield
    finally:random.setstate(python);np.random.set_state(numpy);torch.set_rng_state(cpu);torch.cuda.set_rng_state_all(cuda)

def _bundle(base_path,*,rank=2,seed=42):
    import torch,transformers
    from transformers import AutoTokenizer,Qwen3_5ForConditionalGeneration
    from transformers.models.qwen3_5 import modeling_qwen3_5 as native
    require(transformers.__version__=='5.5.0','TRANSFORMERS_PIN')
    require(torch.__version__.split('+')[0]=='2.10.0','TORCH_PIN')
    require(os.getenv('HF_HUB_OFFLINE')=='1'and os.getenv('TRANSFORMERS_OFFLINE')=='1','OFFLINE_RUNTIME_REQUIRED')
    require(os.getenv('CUDA_VISIBLE_DEVICES')=='0','SINGLE_LOGICAL_CUDA_REQUIRED')
    require(os.getenv('CUBLAS_WORKSPACE_CONFIG')in{':4096:8',':16:8'},'DETERMINISTIC_CUBLAS_REQUIRED')
    verify_base(base_path,PROFILE);_seed(seed)
    require(torch.cuda.device_count()==1 and 'A100'in torch.cuda.get_device_name(0),'EXACT_A100_RUNTIME_REQUIRED')
    # The full-attention setting alone does not select DeltaNet's kernels.
    # Explicitly choose the pinned upstream Torch reference implementations.
    native.causal_conv1d_fn=None;native.causal_conv1d_update=None;native.chunk_gated_delta_rule=None
    native.fused_recurrent_gated_delta_rule=None;native.FusedRMSNormGated=None;native.is_fast_path_available=False
    model=Qwen3_5ForConditionalGeneration.from_pretrained(str(base_path),local_files_only=True,
        trust_remote_code=False,dtype=torch.bfloat16,attn_implementation='eager')
    for parameter in model.parameters():parameter.requires_grad_(False)
    model.config.use_cache=False
    class LoRA(torch.nn.Module):
        def __init__(self,base):
            super().__init__();self.base=base
            self.lora_A=torch.nn.Parameter(torch.randn(rank,base.in_features,dtype=torch.float32)*0.01)
            self.lora_B=torch.nn.Parameter(torch.zeros(base.out_features,rank,dtype=torch.float32))
        def forward(self,value):
            original=self.base(value)
            delta=torch.nn.functional.linear(torch.nn.functional.linear(value.float(),self.lora_A),self.lora_B)
            return original+delta.to(original.dtype)*2.0
    for name in TARGETS:
        linear=model.get_submodule(name);leaf=name.rsplit('.',1)[1]
        require(isinstance(linear,torch.nn.Linear)and linear.in_features==4096 and linear.out_features==(8192 if leaf=='q_proj'else 1024),'LORA_TARGET_GEOMETRY')
        parent,_,attribute=name.rpartition('.');setattr(model.get_submodule(parent),attribute,LoRA(linear))
    model.to('cuda:0')
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant':False})
    adapters={name:parameter for name,parameter in model.named_parameters()if parameter.requires_grad}
    require(set(adapters)=={target+'.lora_'+kind for target in TARGETS for kind in('A','B')}and
        all(parameter.dtype==torch.float32 for parameter in adapters.values()),'LORA_TARGET_CLOSURE')
    require(sum(v.numel()for v in adapters.values())==278528,'LORA_PARAMETER_COUNT')
    tokenizer=AutoTokenizer.from_pretrained(str(base_path),local_files_only=True,trust_remote_code=False)
    manifest=json.loads((Path(base_path)/'tulshe-snapshot.json').read_text())
    tokenizer_rows={row['file']:row['sha256']for row in manifest['files']if row['file']in{'tokenizer.json','tokenizer_config.json','merges.txt','vocab.json'}}
    require(len(tokenizer_rows)==4,'TOKENIZER_PIN')
    kernel={'id':KERNEL,'torch':torch.__version__,'transformers':transformers.__version__,'model_source_sha256':file_sha(native.__file__),
        'attention':'eager','deltanet':'torch_reference','tf32':False,'cublas':os.environ['CUBLAS_WORKSPACE_CONFIG']}
    return {'model':model,'adapters':adapters,'tokenizer':tokenizer,'tokenizer_digest':digest(tokenizer_rows),
        'template_digest':file_sha(Path(base_path)/'chat_template.jinja'),'kernel_profile_digest':digest(kernel),'kernel':kernel}

def _encode(bundle,dataset):
    import torch
    tokenizer=bundle['tokenizer'];encoded={};seen=set()
    for split in('train','evaluation'):
        encoded[split]=[]
        for row in dataset[split]:
            ids=tokenizer(row['text'],add_special_tokens=False,truncation=False)['input_ids']+[tokenizer.eos_token_id]
            require(2<=len(ids)<=MAX_TOKENS,'TRAINING_TOKEN_LIMIT');key=tuple(ids)
            require(key not in seen,'TOKENIZED_SPLIT_LEAKAGE');seen.add(key)
            encoded[split].append(torch.tensor([ids],dtype=torch.long,device='cuda:0'))
    return encoded

def _measure(bundle,encoded,guard):
    import torch
    was_training=bundle['model'].training;bundle['model'].eval();losses=[]
    try:
        with _evaluation_rng(),torch.no_grad():
            for ids in encoded['evaluation']:
                guard();loss=float(bundle['model'](input_ids=ids,labels=ids,use_cache=False).loss)
                require(math.isfinite(loss),'NONFINITE_EVALUATION');losses.append(loss)
        return {'loss':sum(losses)/len(losses),'sequences':len(losses),'quality_qualified':False}
    finally:bundle['model'].train(was_training)

def _export(work,bundle,config,checkpoint):
    from safetensors.torch import save_file
    folder=Path(work)/'adapter';folder.mkdir(mode=0o700)
    tensors={name:p.detach().cpu().contiguous()for name,p in bundle['adapters'].items()}
    path=folder/'adapter_model.safetensors';save_file(tensors,str(path));path.chmod(0o600)
    scan=scan_adapter(path)
    value={'schema_version':'1.0.0','format':'named-lora-parameters-v1','config':config,'adapter_file':path.name,
        'adapter_sha256':scan['sha256'],'checkpoint_digest':checkpoint['checkpoint_digest'],'tensors':scan['tensors'],
        'quality_qualified':False,'production_eligible':False}
    _write(folder/'adapter.json',value);return folder,value

def train(base_path,work_path,*,dataset,steps=4,resume_path=None,rank=2,seed=42,max_wall_seconds=300,cancelled=lambda:False):
    """steps is the target cumulative optimizer count, never an additional count."""
    _budget(steps,rank,seed,max_wall_seconds);validate_dataset(dataset);image=_runtime();started=time.monotonic()
    guard=lambda:_guard(started,max_wall_seconds,cancelled)
    guard();work=Path(work_path);require(work.is_absolute()and not work.is_symlink(),'WORK_SCOPE');work.mkdir(parents=True,exist_ok=True,mode=0o700)
    require(not(work/'adapter').exists()and not(work/'metrics.json').exists(),'EXPERIMENT_ALREADY_EXISTS')
    import torch
    from . import checkpoint as checkpoints
    bundle=_bundle(base_path,rank=rank,seed=seed);guard();encoded=_encode(bundle,dataset)
    optimizer=torch.optim.AdamW(list(bundle['adapters'].values()),lr=1e-4,weight_decay=0,foreach=False,fused=False)
    scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,lr_lambda=lambda _:1.0)
    generator=torch.Generator(device='cpu').manual_seed(seed)
    state={'permutation':torch.randperm(len(encoded['train']),generator=generator).tolist(),'cursor':0,'epoch':0,'global_step':0,'accumulation_steps':0}
    config={**SPEC,'rank':rank,'alpha':4,'dropout':0,'seed':seed,'learning_rate':1e-4,'optimizer':'AdamW','scheduler':'constant-lambda-v1',
        'max_sequence_tokens':MAX_TOKENS,'batch_size':1,'gradient_accumulation_steps':1,'total_steps_cap':4,
        'dataset_digest':dataset_digest(dataset),'content_digest':digest({split:dataset[split]for split in('train','evaluation')}),
        'workspace_namespace':dataset['workspace_namespace'],'tokenizer_digest':bundle['tokenizer_digest'],'template_digest':bundle['template_digest'],
        'training_template':'plain-causal-eos-v1','runtime_image_digest':image,'kernel_profile_digest':bundle['kernel_profile_digest'],'kernel_profile':KERNEL,'targets':list(TARGETS)}
    if resume_path is not None:state=checkpoints.restore(resume_path,adapter_params=bundle['adapters'],optimizer=optimizer,scheduler=scheduler,config=config,extra_rng_generators={'sampler':generator})
    require(state['global_step']<=steps and len(state['permutation'])==len(encoded['train']),'RESUME_CURSOR')
    initial=state['global_step'];before=_measure(bundle,encoded,guard);history=[];status='completed';stop_reason=None
    def commit():return checkpoints.save(work/'checkpoints',adapter_params=bundle['adapters'],optimizer=optimizer,scheduler=scheduler,sampler_state=state,config=config,extra_rng_generators={'sampler':generator})
    checkpoint=commit();bundle['model'].train()
    try:
        while state['global_step']<steps:
            guard()
            if state['cursor']==len(state['permutation']):state.update(permutation=torch.randperm(len(encoded['train']),generator=generator).tolist(),cursor=0,epoch=state['epoch']+1)
            index=state['permutation'][state['cursor']];ids=encoded['train'][index]
            optimizer.zero_grad(set_to_none=True);loss=bundle['model'](input_ids=ids,labels=ids,use_cache=False).loss
            require(bool(torch.isfinite(loss)),'NONFINITE_TRAINING');loss.backward()
            require(all(p.grad is None or bool(torch.isfinite(p.grad).all())for p in bundle['adapters'].values()),'NONFINITE_GRADIENT')
            torch.nn.utils.clip_grad_norm_(list(bundle['adapters'].values()),1.0);guard();optimizer.step();scheduler.step()
            state.update(cursor=state['cursor']+1,global_step=state['global_step']+1)
            checkpoint=commit();history.append({'step':state['global_step'],'loss':float(loss.detach()),'sample_sha256':digest(dataset['train'][index])})
    except (InterruptedError,NativeError)as error:
        if isinstance(error,NativeError)and error.code!='NATIVE_WALL_LIMIT':raise
        status='cancelled';stop_reason='cancelled'if isinstance(error,InterruptedError)else'wall_limit'
        optimizer.zero_grad(set_to_none=True)
        state=checkpoints.restore(checkpoint['checkpoint_path'],adapter_params=bundle['adapters'],optimizer=optimizer,scheduler=scheduler,config=config,extra_rng_generators={'sampler':generator})
    after=None
    if status=='completed':
        try:after=_measure(bundle,encoded,guard);guard()
        except (InterruptedError,NativeError)as error:
            if isinstance(error,NativeError)and error.code!='NATIVE_WALL_LIMIT':raise
            status='cancelled';stop_reason='cancelled'if isinstance(error,InterruptedError)else'wall_limit'
    folder,adapter=_export(work,bundle,config,checkpoint)
    result={'schema_version':'1.0.0',**SPEC,'state':status,'steps':state['global_step']-initial,'total_steps':state['global_step'],
        'history':history,'before':before,'after':after,'stop_reason':stop_reason,'dataset_digest':config['dataset_digest'],
        'adapter_sha256':adapter['adapter_sha256'],'checkpoint_digest':checkpoint['checkpoint_digest'],'tensor_sha256':checkpoint['tensor_sha256'],
        'trainable_parameters':278528,'full_state_resume_supported':True,
        'wall_seconds':time.monotonic()-started,'runtime_image_digest':image,'kernel_profile_digest':bundle['kernel_profile_digest'],
        'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'quality_qualified':False,'production_eligible':False}
    _write(work/'metrics.json',result)
    return {'metrics':result,'checkpoint_path':checkpoint['manifest_path'],'adapter_path':str(folder),'state':status,'total_steps':state['global_step']}

def _duplicate_pairs(items):
    result={}
    for key,value in items:require(key not in result,'ADAPTER_DUPLICATE_KEY');result[key]=value
    return result
def scan_adapter(path,rank=2):
    """Host-safe primitive safetensors inspection; no Torch/model import."""
    require(type(rank)is int and rank==2,'ADAPTER_RANK');path=Path(path)
    require(path.is_file()and not path.is_symlink()and 8<path.stat().st_size<=MAX_ADAPTER,'ADAPTER_SIZE');raw=path.read_bytes()
    length=struct.unpack('<Q',raw[:8])[0];require(2<=length<=131072 and 8+length<len(raw),'ADAPTER_HEADER')
    try:header=json.loads(raw[8:8+length],object_pairs_hook=_duplicate_pairs)
    except (ValueError,UnicodeError):raise NativeError('ADAPTER_HEADER')from None
    require(isinstance(header,dict),'ADAPTER_HEADER');metadata=header.pop('__metadata__',{})
    require(metadata=={},'ADAPTER_METADATA')
    expected={target+'.lora_'+kind:[rank,4096]if kind=='A'else[8192 if target.endswith('q_proj')else 1024,rank]for target in TARGETS for kind in('A','B')}
    require(set(header)==set(expected),'ADAPTER_TARGET_CLOSURE');payload=memoryview(raw)[8+length:];ranges=[];declared={}
    for name,spec in header.items():
        require(isinstance(spec,dict)and set(spec)=={'dtype','shape','data_offsets'}and spec['dtype']=='F32'and spec['shape']==expected[name],'ADAPTER_GEOMETRY')
        offsets=spec['data_offsets'];require(isinstance(offsets,list)and len(offsets)==2 and all(type(v)is int for v in offsets)and
            0<=offsets[0]<offsets[1]<=len(payload)and offsets[1]-offsets[0]==math.prod(expected[name])*4,'ADAPTER_OFFSETS')
        require(all(math.isfinite(v[0])for v in struct.iter_unpack('<f',payload[offsets[0]:offsets[1]])),'ADAPTER_NONFINITE')
        ranges.append(tuple(offsets));declared[name]={'shape':spec['shape'],'dtype':'F32'}
    cursor=0
    for start,end in sorted(ranges):require(start==cursor,'ADAPTER_TENSOR_OVERLAP');cursor=end
    require(cursor==len(payload),'ADAPTER_TRAILING_BYTES')
    return {'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw),'rank':rank,'tensor_count':32,'parameters':278528,'targets':list(TARGETS),'tensors':declared}

def read_adapter(adapter_path,spec=SPEC):
    path=Path(adapter_path);path=path/'adapter.json'if path.is_dir()else path
    require(path.name=='adapter.json'and path.is_file()and not path.is_symlink()and path.stat().st_size<=1024*1024,'ADAPTER_MANIFEST')
    manifest=json.loads(path.read_text(),object_pairs_hook=_duplicate_pairs)
    require(isinstance(manifest,dict)and set(manifest)=={'schema_version','format','config','adapter_file','adapter_sha256','checkpoint_digest','tensors','quality_qualified','production_eligible'},'ADAPTER_MANIFEST')
    config=manifest['config']
    from .checkpoint import validate_config
    validate_config(config)
    require(manifest.get('schema_version')=='1.0.0'and manifest.get('format')=='named-lora-parameters-v1'and
        all(config.get(k)==v for k,v in spec.items())and type(config.get('rank'))is int and config['rank']==2 and
        type(config.get('alpha'))is int and config['alpha']==4 and type(config.get('dropout'))is int and config['dropout']==0 and
        config.get('targets')==list(TARGETS)and manifest.get('adapter_file')=='adapter_model.safetensors','ADAPTER_BASE_MISMATCH')
    require(re.fullmatch(r'[a-f0-9]{64}',str(manifest.get('checkpoint_digest')))
        and manifest['quality_qualified']is False and manifest['production_eligible']is False,'ADAPTER_RELEASE_POLICY')
    file=path.parent/manifest['adapter_file'];scan=scan_adapter(file)
    require(scan['sha256']==manifest.get('adapter_sha256')and scan['tensors']==manifest.get('tensors'),'ADAPTER_INTEGRITY')
    return manifest,file
def _apply(bundle,adapter_path):
    from safetensors.torch import load_file
    import torch
    manifest,path=read_adapter(adapter_path);config=manifest['config']
    require(config.get('runtime_image_digest')==_runtime()and all(config.get(k)==bundle[k]for k in('tokenizer_digest','template_digest','kernel_profile_digest')),'ADAPTER_RUNTIME_CHANGED')
    state=load_file(str(path),device='cpu')
    require(set(state)==set(bundle['adapters']),'ADAPTER_TARGET_CLOSURE')
    with torch.no_grad():
        for name,parameter in bundle['adapters'].items():parameter.copy_(state[name].to(device=parameter.device,dtype=parameter.dtype))
    return manifest

def evaluate(base_path,adapter_path,dataset,*,work_path=None,seed=42,max_wall_seconds=300,cancelled=lambda:False):
    _budget(0,2,seed,max_wall_seconds);validate_dataset(dataset);_runtime();started=time.monotonic();guard=lambda:_guard(started,max_wall_seconds,cancelled)
    accepted,_=read_adapter(adapter_path);require(accepted['config']['dataset_digest']==dataset_digest(dataset),'EVALUATION_DATASET_CHANGED')
    guard();bundle=_bundle(base_path);encoded=_encode(bundle,dataset);before=_measure(bundle,encoded,guard)
    manifest=_apply(bundle,adapter_path);after=_measure(bundle,encoded,guard);guard()
    return {'before':before,'after':after,'adapter_sha256':manifest['adapter_sha256'],'dataset_digest':dataset_digest(dataset),
        'independently_recomputed':True,'kernel_profile_digest':bundle['kernel_profile_digest'],'quality_qualified':False,'production_eligible':False}

def _chat_tokens(tokenizer,prompt):
    """Use the explicit tensor transport across tokenizer default changes."""
    import torch
    ids=tokenizer.apply_chat_template([{'role':'user','content':prompt}],tokenize=True,add_generation_prompt=True,
        enable_thinking=False,return_tensors='pt',return_dict=False)
    require(torch.is_tensor(ids)and ids.ndim==2 and ids.shape[0]==1 and ids.dtype==torch.long and
        1<=ids.shape[1]<=MAX_TOKENS,'INFERENCE_TOKEN_LIMIT')
    return ids

def infer(base_path,adapter_path,prompt,parameters,output_path=None,*,cancelled=lambda:False,max_wall_seconds=300):
    _budget(0,2,42,max_wall_seconds);_runtime();read_adapter(adapter_path)
    require(isinstance(prompt,str)and 1<=len(prompt.encode())<=512 and prompt.isascii()and '\x00'not in prompt,'PROMPT_LIMIT')
    parameters={}if parameters is None else parameters
    require(isinstance(parameters,dict)and not set(parameters)-{'max_output_tokens'}and type(parameters.get('max_output_tokens',12))is int and parameters.get('max_output_tokens',12)in{12,32},'INFERENCE_PRESET')
    started=time.monotonic();guard=lambda:_guard(started,max_wall_seconds,cancelled);guard();bundle=_bundle(base_path);manifest=_apply(bundle,adapter_path)
    import torch
    from transformers import StoppingCriteria,StoppingCriteriaList
    tokenizer=bundle['tokenizer'];model=bundle['model'];model.eval();model.gradient_checkpointing_disable()
    ids=_chat_tokens(tokenizer,prompt).to('cuda:0')
    class Stop(StoppingCriteria):
        def __call__(self,input_ids,scores,**kwargs):guard();return False
    with torch.no_grad():generated=model.generate(input_ids=ids,max_new_tokens=parameters.get('max_output_tokens',12),do_sample=False,
        pad_token_id=tokenizer.eos_token_id,use_cache=True,stopping_criteria=StoppingCriteriaList([Stop()]))
    guard();output=generated[0,ids.shape[1]:];text=tokenizer.decode(output,skip_special_tokens=True)
    return {'text':text,'usage':{'input_tokens':int(ids.shape[1]),'output_tokens':int(len(output)),'total_tokens':int(ids.shape[1]+len(output))},
        **SPEC,'adapter_sha256':manifest['adapter_sha256'],'dataset_digest':manifest['config']['dataset_digest'],
        'engine':'native-private-qwen35-lora','synthetic':False,'quality_qualified':False,'production_eligible':False,
        'wall_seconds':time.monotonic()-started,'kernel_profile_digest':bundle['kernel_profile_digest']}
