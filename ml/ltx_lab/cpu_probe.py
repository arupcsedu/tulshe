"""Tiny tensor-only LoRA mechanics check; no base model load or GPU access."""
import json
import os


def run():
    import torch
    from .engine import attach_lora, adapter_tensors, preserve_reference_prefix, reference_latent_evidence
    assert os.getenv('CUDA_VISIBLE_DEVICES', '') == ''
    assert not torch.cuda.is_initialized()
    class Attention(torch.nn.Module):
        def __init__(self):
            super().__init__(); self.to_q=torch.nn.Linear(4,4); self.to_v=torch.nn.Linear(4,4)
        def forward(self,x): return self.to_q(x)+self.to_v(x)
    class Block(torch.nn.Module):
        def __init__(self): super().__init__(); self.attn1=Attention(); self.attn2=Attention()
        def forward(self,x): return self.attn2(self.attn1(x))
    class Model(torch.nn.Module):
        def __init__(self): super().__init__(); self.transformer_blocks=torch.nn.ModuleList([Block()for _ in range(4)])
        def forward(self,x):
            for block in self.transformer_blocks: x=block(x)
            return x
    torch.manual_seed(7); model=Model(); before_weights={k:v.detach().clone()for k,v in model.named_parameters()}
    inputs=torch.randn(2,4); baseline=model(inputs).detach().clone(); modules=attach_lora(model,2)
    assert torch.equal(baseline,model(inputs)); tensors=adapter_tensors(modules)
    optimizer=torch.optim.AdamW(list(tensors.values()),lr=.01); norms=[]
    for _ in range(2):
        optimizer.zero_grad(); loss=model(inputs).square().mean(); loss.backward()
        norm=float(torch.nn.utils.clip_grad_norm_(list(tensors.values()),1.)); assert norm>0
        optimizer.step(); norms.append(norm)
    assert not torch.equal(baseline,model(inputs))
    for name,value in before_weights.items():
        parent,leaf=name.rsplit('.',1); assert torch.equal(model.get_submodule(parent).base.get_parameter(leaf),value)
    assert all(k.startswith('diffusion_model.transformer_blocks.')for k in tensors)
    original=torch.arange(24,dtype=torch.float32).reshape(1,6,4);state=original.clone();prefix=state[:,:2].clone()
    for _ in range(8):state=preserve_reference_prefix(state-.125,prefix)
    assert torch.equal(state[:,:2],prefix)
    assert torch.equal(state[:,2:],torch.arange(24,dtype=torch.float32).reshape(1,6,4)[:,2:]-1)
    assert preserve_reference_prefix(state,None)is state
    latent=state.reshape(1,3,2,1,4).permute(0,4,1,2,3).contiguous()
    clean=original.reshape(1,3,2,1,4).permute(0,4,1,2,3).contiguous()
    evidence=reference_latent_evidence(latent,clean,True)
    assert evidence=={'reference_prefix_exact':True,'reference_latent_planes':1,
        'reference_prefix_tokens':2,'reference_prefix_elements':8}
    corrupted=latent.clone();corrupted[:,:,0]+=1
    from ml.native.profiles import NativeError
    try:reference_latent_evidence(corrupted,clean,True)
    except NativeError as error:assert error.code=='LAB_REFERENCE_PREFIX_CHANGED'
    else:raise AssertionError('Changed reference prefix must fail closed')
    assert not torch.cuda.is_initialized()
    return {'schema_version':'ltx-lab-cpu-tensor-probe-v1','passed':True,'device':'cpu',
        'torch_version':torch.__version__,'updates':2,'gradient_norms':norms,
        'trainable_parameters':sum(x.numel()for x in tensors.values()),'base_weights_unchanged':True,
        'adapter_changed_output':True,'reference_prefix_preserved':True,'reference_prefix_evidence':evidence,
        'unconditioned_update_unchanged':True,
        'native_ltx_model_loaded':False,'gpu_calls':0,'quality_qualified':False}


if __name__=='__main__': print(json.dumps(run(),sort_keys=True))
