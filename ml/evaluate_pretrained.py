"""Independent held-out recomputation from immutable base and candidate tensors."""
import json,math
from pathlib import Path
from .pipeline import check_dataset,TrainingError,file_digest,digest
from .pretrained import snapshot,encoded_splits,BASE_DIGEST

def evaluate(base,experiment):
    import torch
    from transformers import AutoModelForCausalLM,AutoTokenizer
    from safetensors.torch import load_file
    experiment=Path(experiment);checkpoint=json.loads((experiment/'checkpoint.json').read_text());data=checkpoint['dataset_manifest'];check_dataset(data);config=checkpoint['config']
    snapshot(base)
    if config['base_checkpoint_digest']!=BASE_DIGEST or config['dataset_digest']!=digest(data):raise TrainingError('BASE_INCOMPATIBLE','Evaluation base and data pins differ')
    tokenizer=AutoTokenizer.from_pretrained(str(base),local_files_only=True,trust_remote_code=False)
    _,heldout=encoded_splits(tokenizer,data,config['max_sequence_tokens'])
    torch.set_num_threads(4);torch.manual_seed(config['seed']);torch.use_deterministic_algorithms(True)
    model=AutoModelForCausalLM.from_pretrained(str(base),local_files_only=True,trust_remote_code=False,dtype=torch.float32,attn_implementation='eager');model.eval()
    def measure():
        with torch.no_grad():loss=sum(float(model(input_ids=item,labels=item,use_cache=False).loss) for item in heldout)/len(heldout)
        return {'loss':loss,'perplexity':math.exp(min(loss,50)),'sequences':len(heldout)}
    baseline=measure();state=load_file(str(experiment/'adapter.safetensors'),device='cpu');seen=set();rank=config['rank']
    class LoRA(torch.nn.Module):
        def __init__(self,base,name):
            super().__init__();self.base=base;left=name+'.lora_A';right=name+'.lora_B';a=state[left];b=state[right]
            if a.shape!=(rank,base.in_features) or b.shape!=(base.out_features,rank) or not torch.isfinite(a).all() or not torch.isfinite(b).all():raise TrainingError('CORRUPT_ARTIFACT','Evaluation tensor shape or values differ')
            self.a=a;self.b=b;seen.update([left,right])
        def forward(self,value):return self.base(value)+(value@self.a.T)@self.b.T
    for name in config['targets']:
        parent,_,leaf=name.rpartition('.');linear=model.get_submodule(name)
        if not isinstance(linear,torch.nn.Linear):raise TrainingError('BASE_INCOMPATIBLE','Evaluation target is not a linear projection')
        setattr(model.get_submodule(parent),leaf,LoRA(linear,name))
    if seen!=set(state):raise TrainingError('CORRUPT_ARTIFACT','Unexpected tensors in evaluated adapter')
    measured=measure()
    return {'before':baseline,'after':measured,'adapter_sha256':file_digest(experiment/'adapter.safetensors'),'checkpoint_digest':checkpoint['checkpoint_digest'],'dataset_digest':digest(data),'base_checkpoint_digest':BASE_DIGEST,'runtime':{'torch':torch.__version__,'transformers':__import__('transformers').__version__},'quality_qualified':False}
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--experiment',required=True);a=p.parse_args()
    print('TULSHE_EVALUATION='+json.dumps(evaluate(a.base,a.experiment),sort_keys=True))
