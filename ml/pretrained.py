"""Bounded offline LoRA/SFT on an actual immutable pretrained causal model.

Run in the isolated training image. No production database, user prompts, network,
provider credentials or application wallet is accessible to the experiment.
"""
import argparse,json,math,os,random,time
from pathlib import Path
from .pipeline import TrainingError,check_dataset,digest,file_digest,tuple_tree,write_json

MODEL='HuggingFaceTB/SmolLM2-135M'
REVISION='93efa2f097d58c2a74874c7e644dbc9b0cee75a2'
BASE_DIGEST='41ba402c79f59abd6ae1b20f376fdc654bb6974d4eee3f435e83990aef258f81'

def encoded_splits(tokenizer,data,maximum):
    import torch
    def encode(text):
        encoded=tokenizer(text,return_tensors='pt',truncation=True,max_length=maximum-1,add_special_tokens=False)['input_ids']
        if encoded.shape[1]<1:raise TrainingError('EMPTY_DATASET','A training sequence has no admitted tokens')
        return torch.cat([encoded,torch.tensor([[tokenizer.eos_token_id]])],dim=1)
    training=[encode(text) for text in data['train']];evaluation=[encode(text) for text in data['evaluation']]
    a=[tuple(row[0].tolist()) for row in training];b=[tuple(row[0].tolist()) for row in evaluation]
    if len(set(a))!=len(a) or len(set(b))!=len(b) or set(a)&set(b):raise TrainingError('SPLIT_LEAKAGE','Exact truncated tokenizer sequences must be deduplicated and disjoint')
    return training,evaluation

def snapshot(path):
    path=Path(path);manifest=json.loads((path/'tulshe-snapshot.json').read_text())
    if manifest.get('model_id')!=MODEL or manifest.get('upstream_revision')!=REVISION:raise TrainingError('BASE_INCOMPATIBLE','Only the reviewed immutable pretrained smoke base is allowed')
    if manifest.get('checkpoint_digest')!=BASE_DIGEST or manifest.get('checkpoint_digest')!=digest(manifest['files']):raise TrainingError('CORRUPT_ARTIFACT','Snapshot manifest integrity mismatch')
    for row in manifest['files']:
        file=path/row['file']
        if file.parent.resolve()!=path.resolve() or not file.is_file() or file.stat().st_size!=row['size_bytes'] or file_digest(file)!=row['sha256']:raise TrainingError('CORRUPT_ARTIFACT','Pretrained snapshot bytes differ from the approved manifest')
        if file.suffix in {'.py','.bin','.pt','.pkl'}:raise TrainingError('UNREVIEWED_CODE','Custom code and pickle model weights are disabled')
    return manifest

def train(manifest_path,snapshot_path,output_dir,*,steps=8,resume=None,rank=4,seed=31,learning_rate=.001,max_wall_seconds=180,max_sequence_tokens=64,cancelled=lambda:False):
    run_started=time.monotonic()
    import torch
    from transformers import AutoModelForCausalLM,AutoTokenizer
    from safetensors.torch import save_file,load_file
    data=json.loads(Path(manifest_path).read_text());check_dataset(data)
    if isinstance(steps,bool) or not isinstance(steps,int) or not 0<=steps<=1000 or isinstance(rank,bool) or not isinstance(rank,int) or not 1<=rank<=8 or isinstance(seed,bool) or not isinstance(seed,int) or not 0<=seed<=2147483647 or not 8<=max_sequence_tokens<=256 or not 0<learning_rate<=.01 or isinstance(max_wall_seconds,bool) or not 0<max_wall_seconds<=600:raise TrainingError('TRAINING_BUDGET','Pretrained experiment exceeds its local resource envelope')
    if len(data['train'])+len(data['evaluation'])>128 or any(len(value.encode())>4096 for value in data['train']+data['evaluation']):raise TrainingError('TRAINING_BUDGET','The local synthetic dataset exceeds its bound')
    base=snapshot(snapshot_path);output=Path(output_dir);output.mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(min(4,os.cpu_count() or 1));torch.use_deterministic_algorithms(True)
    torch.manual_seed(seed);rng=random.Random(seed)
    tokenizer=AutoTokenizer.from_pretrained(str(snapshot_path),local_files_only=True,trust_remote_code=False)
    training,evaluation=encoded_splits(tokenizer,data,max_sequence_tokens)
    model=AutoModelForCausalLM.from_pretrained(str(snapshot_path),local_files_only=True,trust_remote_code=False,dtype=torch.float32,attn_implementation='eager')
    for parameter in model.parameters():parameter.requires_grad_(False)
    class LoRALinear(torch.nn.Module):
        def __init__(self,linear):
            super().__init__();self.base=linear
            self.lora_A=torch.nn.Parameter(torch.randn(rank,linear.in_features)*.01)
            self.lora_B=torch.nn.Parameter(torch.zeros(linear.out_features,rank))
        def forward(self,value):return self.base(value)+(value@self.lora_A.T)@self.lora_B.T
    targets=[]
    for name,module in list(model.named_modules()):
        if name.split('.')[-1] in {'q_proj','v_proj'} and isinstance(module,torch.nn.Linear):
            parent_path,_,leaf=name.rpartition('.');parent=model.get_submodule(parent_path)
            setattr(parent,leaf,LoRALinear(module));targets.append(name)
    if not targets:raise TrainingError('BASE_INCOMPATIBLE','The reviewed base has no supported LoRA target projections')
    adapters={name:parameter for name,parameter in model.named_parameters() if parameter.requires_grad}
    optimizer=torch.optim.AdamW(list(adapters.values()),lr=learning_rate,weight_decay=0)
    cursor=0;fingerprint=digest(data)
    config={'model_id':MODEL,'upstream_revision':REVISION,'base_checkpoint_digest':base['checkpoint_digest'],'dataset_digest':fingerprint,'rank':rank,'seed':seed,'learning_rate':learning_rate,'max_sequence_tokens':max_sequence_tokens,'targets':targets,'optimizer':'AdamW','dtype':'float32','device':'cpu','template':'plain-causal-eos-v1'}
    if resume:
        metadata=json.loads(Path(resume).read_text())
        if Path(metadata['tensor_file']).name!=metadata['tensor_file'] or not metadata['tensor_file'].endswith('.safetensors'):raise TrainingError('CORRUPT_ARTIFACT','Checkpoint tensor path must stay within its experiment')
        checkpoint=Path(resume).parent/metadata['tensor_file']
        if metadata.get('config')!=config:raise TrainingError('RESUME_MISMATCH','Resume requires identical base, rights, tokenizer, split, optimizer and limits')
        if file_digest(checkpoint)!=metadata['tensor_sha256'] or metadata.get('checkpoint_digest')!=digest({k:v for k,v in metadata.items() if k!='checkpoint_digest'}):raise TrainingError('CORRUPT_ARTIFACT','Training checkpoint integrity mismatch')
        state=load_file(str(checkpoint),device='cpu')
        if any(name not in state or state[name].shape!=parameter.shape or not torch.isfinite(state[name]).all() for name,parameter in adapters.items()):raise TrainingError('CORRUPT_ARTIFACT','Adapter state shape or values differ')
        with torch.no_grad():
            for name,parameter in adapters.items():parameter.copy_(state[name])
        loaded={'param_groups':metadata['optimizer_param_groups'],'state':{}}
        for index in metadata['optimizer_state_indices']:
            loaded['state'][index]={key:state[f'optimizer.{index}.{key}'] for key in ('step','exp_avg','exp_avg_sq')}
        optimizer.load_state_dict(loaded);torch.set_rng_state(state['rng.torch']);rng.setstate(tuple_tree(metadata['python_rng_state']));cursor=metadata['data_cursor']
    def evaluate():
        model.eval()
        with torch.no_grad():loss=sum(float(model(input_ids=item,labels=item,use_cache=False).loss) for item in evaluation)/len(evaluation)
        return {'loss':loss,'perplexity':math.exp(min(loss,50)),'sequences':len(evaluation)}
    before=evaluate();started=time.monotonic();state_name='completed';executed=0
    model.train()
    for _ in range(steps):
        if cancelled():state_name='cancelled';break
        if time.monotonic()-run_started>=max_wall_seconds:state_name='stopped_budget';break
        item=training[rng.randrange(len(training))];optimizer.zero_grad(set_to_none=True)
        loss=model(input_ids=item,labels=item,use_cache=False).loss
        if not torch.isfinite(loss):raise TrainingError('NONFINITE_TRAINING','Training loss became nonfinite')
        loss.backward();torch.nn.utils.clip_grad_norm_(list(adapters.values()),1.0);optimizer.step();cursor+=1;executed+=1
    tensor_state={name:parameter.detach().cpu().contiguous() for name,parameter in adapters.items()};tensor_state['rng.torch']=torch.get_rng_state()
    optimizer_state=optimizer.state_dict()
    for index,values in optimizer_state['state'].items():
        for name,value in values.items():tensor_state[f'optimizer.{index}.{name}']=value.detach().cpu().contiguous()
    tensor_path=output/'checkpoint.safetensors';temporary=output/'checkpoint.safetensors.tmp';save_file(tensor_state,str(temporary));os.replace(temporary,tensor_path)
    checkpoint={'schema_version':'1.0.0','config':config,'tensor_file':tensor_path.name,'tensor_sha256':file_digest(tensor_path),'dataset_manifest':data,'python_rng_state':rng.getstate(),'data_cursor':cursor,'optimizer_param_groups':optimizer_state['param_groups'],'optimizer_state_indices':list(optimizer_state['state']),'state':state_name,'environment_profile':'cpu-pretrained-lora','gpu_seconds':0,'money_minor':0}
    checkpoint['checkpoint_digest']=digest(checkpoint);write_json(output/'checkpoint.json',checkpoint)
    # Separate runtime-loadable adapter excludes optimizer/RNG and all base weights.
    save_file({name:value for name,value in tensor_state.items() if name in adapters},str(output/'adapter.safetensors'))
    metrics={'schema_version':'1.0.0','model_id':MODEL,'upstream_revision':REVISION,'base_checkpoint_digest':base['checkpoint_digest'],'dataset_digest':fingerprint,'checkpoint_digest':checkpoint['checkpoint_digest'],'adapter_sha256':file_digest(output/'adapter.safetensors'),'trainable_parameters':sum(p.numel() for p in adapters.values()),'frozen_parameters':sum(p.numel() for p in model.parameters() if not p.requires_grad),'steps':executed,'total_steps':cursor,'before':before,'after':evaluate(),'state':state_name,'wall_seconds':time.monotonic()-run_started,'training_loop_seconds':time.monotonic()-started,'gpu_seconds':0,'money_minor':0,'runtime':{'torch':torch.__version__,'transformers':__import__('transformers').__version__},'production_quality_qualified':False}
    write_json(output/'metrics.json',metrics)
    return metrics

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--dataset',required=True);parser.add_argument('--snapshot',required=True);parser.add_argument('--output',required=True);parser.add_argument('--resume');parser.add_argument('--steps',type=int,default=8);parser.add_argument('--max-wall-seconds',type=float,default=180)
    args=parser.parse_args();print(json.dumps(train(args.dataset,args.snapshot,args.output,steps=args.steps,resume=args.resume,max_wall_seconds=args.max_wall_seconds),indent=2))
