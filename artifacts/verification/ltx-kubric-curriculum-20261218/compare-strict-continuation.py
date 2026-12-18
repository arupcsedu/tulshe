"""CPU-only comparison under the preregistered exact continuation criterion."""
from pathlib import Path
import argparse,hashlib,json,math,struct
import torch
from safetensors.torch import load_file
root=Path('/probes')
def sha(path):
 with path.open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def load(path):return json.loads(path.read_bytes())
def exact(left,right):
 if isinstance(left,torch.Tensor):
  return isinstance(right,torch.Tensor)and left.dtype==right.dtype and tuple(left.shape)==tuple(right.shape)and torch.equal(left.detach().cpu().contiguous().reshape(-1).view(torch.uint8),right.detach().cpu().contiguous().reshape(-1).view(torch.uint8))
 if type(left)is not type(right):return False
 if type(left)is dict:
  return left.keys()==right.keys()and all(exact(key,next(k for k in right if k==key))and exact(left[key],right[key])for key in left)
 if type(left)in{list,tuple}:return len(left)==len(right)and all(exact(a,b)for a,b in zip(left,right))
 if type(left)is float:return struct.pack('!d',left)==struct.pack('!d',right)
 return left==right
parser=argparse.ArgumentParser();parser.add_argument('--left',required=True);parser.add_argument('--right',required=True);args=parser.parse_args()
plan_path=root/'deterministic-continuation-plan-v2.json';plan=load(plan_path)
assert args.left in plan['operations']and args.right in plan['operations']
def inspect(name):
 directory=root/name;receipt=load(directory/'receipt.json');intent=load(directory/'inputs/intent.json');config=load(directory/'inputs/config.json');result=load(directory/'output/training/result.json');checks={}
 checks['terminal']=receipt['status']=='completed'and all(receipt['custody'].values())
 checks['result_sha']=sha(directory/'output/training/result.json')==receipt['result_sha256']
 checks['intent_sha']=sha(directory/'inputs/intent.json')==receipt['intent_sha256']
 checks['config']=exact(config,plan['config'])and result['config_digest']==plan['config']['config_digest']
 checks['runtime_pins']=intent['image_digest']==plan['image_digest']and intent['executor_digest']==plan['executor_digest']and intent['engine_digest']==plan['engine_digest']
 checks['physical_gpu']=intent['device']==result['physical_device']==4 and intent['gpu_uuid']==result['physical_uuid']=='GPU-65be4c86-ba09-d1e9-808c-982249492645'
 checks['policy']=exact(result['deterministic_policy'],plan['config']['deterministic_policy'])
 observed=result['deterministic_runtime'];expected_flags=set(plan['config']['deterministic_policy'])-{'schema_version','cublas_workspace_config','unmasked_attention','masked_attention'};checks['observed_flags']=expected_flags<=set(observed)and all(exact(observed[key],plan['config']['deterministic_policy'][key])for key in expected_flags)
 checks['observed_attention']=observed['attention']['module_count']>0 and observed['attention']['unmasked_labels']==observed['attention']['masked_labels']==['SDPA[MATH]']
 checks['step_counts']=result['training']['updates']==result['training']['optimizer_steps']==4
 checks['new_step_count']=result['training']['new_updates']==(2 if 'resume' in name else 4)
 cache=load(directory/'output/training/cache/manifest.json');checks['cache_integrity']=all(sha(directory/'output/training/cache'/key)==value['sha256']for key,value in cache.items())
 final=result['final_checkpoint'];path=directory/'output/training/checkpoints'/final['path'];manifest=load(path/'manifest.json')
 checks['final_manifest']=sha(path/'manifest.json')==final['manifest_sha256']and final['step']==manifest['step']==4 and manifest['config_digest']==config['config_digest']
 checks['final_files']=exact(final['files'],manifest['files'])and all(sha(path/key)==value['sha256']and(path/key).stat().st_size==value['size_bytes']for key,value in manifest['files'].items())
 state=torch.load(path/'state.pt',map_location='cpu',weights_only=True);weights=load_file(str(path/'weights.safetensors'));adapter_path=directory/'output/training/adapter_model.safetensors';adapter=load_file(str(adapter_path))
 checks['adapter_integrity']=sha(adapter_path)==result['adapter_sha256']and exact(adapter,weights)
 checks['state_history']=state['step']==4 and exact(state['losses'],result['training']['losses'])and exact(state['grad_norms'],result['training']['grad_norms'])
 checks['full_state_present']=state['cuda_rng']is not None and bool(state['optimizer']['state'])and isinstance(state['cpu_rng'],torch.Tensor)
 return {'checks':checks,'receipt_sha256':sha(directory/'receipt.json'),'result_sha256':sha(directory/'output/training/result.json'),'final_manifest_sha256':final['manifest_sha256'],'result':result,'cache':cache,'state':state,'weights':weights}
a=inspect(args.left);b=inspect(args.right)
checks={'left_integrity':all(a['checks'].values()),'right_integrity':all(b['checks'].values()),'adapter_sha256':a['result']['adapter_sha256']==b['result']['adapter_sha256'],'loss_history':exact(a['result']['training']['losses'],b['result']['training']['losses']),'gradient_history':exact(a['result']['training']['grad_norms'],b['result']['training']['grad_norms']),'cache_hashes':exact(a['cache'],b['cache']),'final_weight_tensors':exact(a['weights'],b['weights']),'final_optimizer_state':exact(a['state']['optimizer'],b['state']['optimizer']),'final_cpu_rng':exact(a['state']['cpu_rng'],b['state']['cpu_rng']),'final_cuda_rng':exact(a['state']['cuda_rng'],b['state']['cuda_rng']),'final_all_state_tensors_and_primitives':exact(a['state'],b['state']),'cuda_not_initialized':not torch.cuda.is_initialized()}
value={'schema_version':'ltx-kubric-strict-state-comparison-v2','plan_sha256':sha(plan_path),'source_commit':plan['source_commit'],'left':args.left,'right':args.right,'checks':checks,'passed':all(checks.values()),'left_integrity':a['checks'],'right_integrity':b['checks'],'left_receipt_sha256':a['receipt_sha256'],'right_receipt_sha256':b['receipt_sha256'],'left_final_manifest_sha256':a['final_manifest_sha256'],'right_final_manifest_sha256':b['final_manifest_sha256'],'adapter_sha256':a['result']['adapter_sha256']if checks['adapter_sha256']else None,'quality_qualified':False,'main_app_resume_qualified':False,'techniques_completed':False,'scope':plan['scope']}
print(json.dumps(value,sort_keys=True,separators=(',',':')));raise SystemExit(0 if value['passed']else 2)
