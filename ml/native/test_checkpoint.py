"""Pure policy tests plus actual CPU tensor roundtrips when Torch is installed."""
from copy import deepcopy
import hashlib,importlib.util,json,random
from pathlib import Path
import pytest
from . import checkpoint as c

TENSORS_AVAILABLE=all(importlib.util.find_spec(name)is not None for name in('torch','numpy','safetensors'))

def config():return {**{key:'a'*64 for key in c.DIGEST_FIELDS},'runtime_image_digest':'sha256:'+'b'*64,
    'workspace_namespace':'owned-fixture','optimizer':'AdamW','learning_rate':0.001,'scheduler':'constant-lambda-v1'}
def sampler():return {'permutation':[2,0,1],'cursor':1,'epoch':0,'global_step':1,'accumulation_steps':0}

@pytest.mark.parametrize('key',c.DIGEST_FIELDS)
def test_missing_dependency_pin_fails_before_tensor_import(key,monkeypatch,tmp_path):
    value=config();value.pop(key)
    monkeypatch.setattr(c,'_libraries',lambda:pytest.fail('Unpinned metadata imported the tensor runtime'))
    with pytest.raises(c.CheckpointError):c.save(tmp_path,adapter_params={'a':object()},optimizer=None,scheduler=None,sampler_state=sampler(),config=value)

@pytest.mark.parametrize('extra',[{'train':['private text']},{'nested':{'prompt':'secret'}},{'description':'raw private sentence'},
    {'examples':[]},{'temperature':float('nan')}])
def test_checkpoint_configuration_never_accepts_raw_examples_or_nonfinite_values(extra):
    with pytest.raises(c.CheckpointError):c.validate_config({**config(),**extra})

@pytest.mark.parametrize('update',[{'permutation':[0,0,1]},{'cursor':True},{'cursor':4},{'epoch':-1},
    {'global_step':True},{'accumulation_steps':1},{'text':'private'}])
def test_only_valid_completed_optimizer_boundary_sampler_is_resumable(update):
    with pytest.raises(c.CheckpointError):c.validate_sampler({**sampler(),**update})

def test_optimizer_name_map_with_fakes_rejects_base_parameters_and_duplicates():
    AdamW=type('AdamW',(),{'__module__':'torch.optim.adamw'})
    parameter=object();optimizer=AdamW();optimizer.param_groups=[{'params':[parameter],'lr':0.001}]
    assert c._optimizer(optimizer,{'adapter':parameter})[0]['names']==['adapter']
    optimizer.param_groups[0]['params'].append(object())
    with pytest.raises(c.CheckpointError):c._optimizer(optimizer,{'adapter':parameter})
    optimizer.param_groups[0]['params']=[parameter,parameter]
    with pytest.raises(c.CheckpointError):c._optimizer(optimizer,{'adapter':parameter})

def test_scheduler_primitive_schema_rejects_callable_state_with_fake():
    LambdaLR=type('LambdaLR',(),{'__module__':'torch.optim.lr_scheduler','state_dict':lambda self:{'lr_lambdas':[None],'last_epoch':0}})
    assert c._scheduler(LambdaLR())['class']=='LambdaLR'
    LambdaLR.state_dict=lambda self:{'lr_lambdas':[{'unreviewed':'callable'}],'last_epoch':0}
    with pytest.raises(c.CheckpointError):c._scheduler(LambdaLR())

def test_byte_bounds_and_configuration_state_types_are_strict():
    for value in(True,0,-1,c.MAX_BYTES+1,'512'):
        with pytest.raises(c.CheckpointError):c._bound(value)
    assert c._same_types({'counter':1,'lr':[0.1]},{'counter':0,'lr':[0.2]})
    assert not c._same_types({'counter':True},{'counter':1})

def fake_receipt(folder):
    folder.mkdir();raw=b'bounded-fake-tensor-file';file=folder/'state.safetensors';file.write_bytes(raw);file.chmod(0o600)
    m={'schema_version':c.VERSION,'config':config(),'config_digest':c.digest(config()),'adapter_spec':[],
       'optimizer':{},'scheduler':{},'sampler_state':sampler(),'rng':{},'tensor_file':file.name,
       'tensor_sha256':hashlib.sha256(raw).hexdigest(),'tensor_bytes':len(raw),'tensor_specs':{}}
    m['checkpoint_digest']=c.digest(m);(folder/'manifest.json').write_bytes(c.packed(m));(folder/'manifest.json').chmod(0o600)
    return m

def test_corrupt_file_unbound_file_and_config_change_deny_before_mutation(tmp_path,monkeypatch):
    folder=tmp_path/'checkpoint';fake_receipt(folder)
    monkeypatch.setattr(c,'_libraries',lambda:pytest.fail('Invalid checkpoint reached tensor runtime/mutation'))
    bad=config();bad['dataset_digest']='f'*64
    with pytest.raises(c.CheckpointError):c.restore(folder,adapter_params={'a':object()},optimizer=None,scheduler=None,config=bad)
    (folder/'extra.txt').write_text('unbound')
    with pytest.raises(c.CheckpointError):c._read(folder,c.MAX_BYTES)
    (folder/'extra.txt').unlink();(folder/'state.safetensors').write_bytes(b'corrupt')
    with pytest.raises(c.CheckpointError):c._read(folder,c.MAX_BYTES)

@pytest.mark.skipif(not TENSORS_AVAILABLE,reason='Actual CPU Torch/NumPy/safetensors are exercised in the pinned worker image')
def test_real_cpu_optimizer_scheduler_sampler_rng_resume_matches_uninterrupted(tmp_path):
    import torch,numpy as np
    def setup():
        random.seed(42);np.random.seed(42);torch.manual_seed(42)
        parameter=torch.nn.Parameter(torch.randn(2,3));optimizer=torch.optim.AdamW([parameter],lr=0.001,weight_decay=0,foreach=False)
        scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,lr_lambda=lambda _:1.0);generator=torch.Generator().manual_seed(42)
        return parameter,optimizer,scheduler,generator
    def step(parameter,optimizer,scheduler):
        optimizer.zero_grad();loss=(parameter-torch.rand_like(parameter)).square().sum();loss.backward();optimizer.step();scheduler.step()
    a,opt,sch,g=setup()
    for _ in range(4):step(a,opt,sch)
    direct=a.detach().clone();expected_opt=deepcopy(opt.state_dict())
    a,opt,sch,g=setup()
    for _ in range(2):step(a,opt,sch)
    state={'permutation':[0,1,2],'cursor':2,'epoch':0,'global_step':2,'accumulation_steps':0}
    saved=c.save(tmp_path/'snapshots',adapter_params={'a':a},optimizer=opt,scheduler=sch,sampler_state=state,config=config(),extra_rng_generators={'sampler':g})
    a,opt,sch,g=setup();restored=c.restore(saved['manifest_path'],adapter_params={'a':a},optimizer=opt,scheduler=sch,config=config(),extra_rng_generators={'sampler':g})
    assert restored==state
    for _ in range(2):step(a,opt,sch)
    assert torch.equal(direct,a)
    for name,tensor in expected_opt['state'][0].items():assert torch.equal(tensor,opt.state_dict()['state'][0][name])
    manifest=json.loads(Path(saved['manifest_path']).read_text());assert not any(key in json.dumps(manifest)for key in('private text','prompt'))

@pytest.mark.skipif(not TENSORS_AVAILABLE,reason='Actual CPU Torch validation belongs to the pinned worker image')
def test_real_tensor_corruption_does_not_mutate_target(tmp_path):
    import torch
    parameter=torch.nn.Parameter(torch.ones(2,2));optimizer=torch.optim.AdamW([parameter],lr=0.001);scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,lr_lambda=lambda _:1.0)
    state={**sampler(),'global_step':0,'cursor':0}
    saved=c.save(tmp_path/'snapshots',adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,sampler_state=state,config=config())
    path=Path(saved['checkpoint_path'])/'state.safetensors';raw=bytearray(path.read_bytes());raw[-1]^=1;path.write_bytes(raw)
    before=parameter.detach().clone()
    with pytest.raises(c.CheckpointError):c.restore(saved['checkpoint_path'],adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,config=config())
    assert torch.equal(before,parameter)

@pytest.mark.skipif(not TENSORS_AVAILABLE,reason='All-domain actual Torch resume proof runs in pinned worker image')
def test_actual_full_state_resume_crosses_epoch_and_restores_every_random_stream(tmp_path):
    import torch,numpy as np
    def setup():
        random.seed(42);np.random.seed(42);torch.manual_seed(42)
        parameter=torch.nn.Parameter(torch.randn(2,3));optimizer=torch.optim.AdamW([parameter],lr=0.001,weight_decay=0,foreach=False)
        scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,lr_lambda=lambda _:1.0);generator=torch.Generator().manual_seed(17)
        state={'permutation':torch.randperm(3,generator=generator).tolist(),'cursor':0,'epoch':0,'global_step':0,'accumulation_steps':0}
        return parameter,optimizer,scheduler,generator,state
    def step(parameter,optimizer,scheduler,generator,state):
        if state['cursor']==3:state.update(permutation=torch.randperm(3,generator=generator).tolist(),cursor=0,epoch=state['epoch']+1)
        index=state['permutation'][state['cursor']]
        noise=torch.rand_like(parameter)+random.random()+float(np.random.rand())+torch.rand((),generator=generator)+index
        optimizer.zero_grad();loss=(parameter-noise).square().mean();loss.backward();optimizer.step();scheduler.step()
        state.update(cursor=state['cursor']+1,global_step=state['global_step']+1)
    def commit(root,values):
        parameter,optimizer,scheduler,generator,state=values
        return c.save(root,adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,sampler_state=state,config=config(),extra_rng_generators={'sampler':generator})
    direct=setup()
    for _ in range(4):step(*direct)
    full=commit(tmp_path/'uninterrupted',direct)
    interrupted=setup()
    for _ in range(2):step(*interrupted)
    partial=commit(tmp_path/'partial',interrupted)
    resumed=setup();parameter,optimizer,scheduler,generator,_=resumed
    state=c.restore(partial['manifest_path'],adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,config=config(),extra_rng_generators={'sampler':generator})
    resumed=(parameter,optimizer,scheduler,generator,state)
    for _ in range(2):step(*resumed)
    final=commit(tmp_path/'resumed',resumed)
    assert state['epoch']==1 and state['cursor']==1 and state['global_step']==4
    assert final['tensor_sha256']==full['tensor_sha256']and final['checkpoint_digest']==full['checkpoint_digest']
    assert Path(final['manifest_path']).read_bytes()==Path(full['manifest_path']).read_bytes()
    assert torch.equal(parameter,direct[0])


@pytest.mark.skipif(not TENSORS_AVAILABLE,reason='Semantic tensor corruption is verified in pinned worker image')
def test_rehashed_but_invalid_tensor_shape_fails_before_any_caller_state_changes(tmp_path):
    import torch,numpy as np
    from safetensors.torch import load_file,save_file
    parameter=torch.nn.Parameter(torch.ones(2,2));optimizer=torch.optim.AdamW([parameter],lr=0.001)
    scheduler=torch.optim.lr_scheduler.LambdaLR(optimizer,lr_lambda=lambda _:1.0)
    saved=c.save(tmp_path/'snapshots',adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,
        sampler_state={**sampler(),'global_step':0,'cursor':0},config=config())
    folder=Path(saved['checkpoint_path']);file=folder/'state.safetensors';tensors=load_file(str(file));tensors['adapter.0']=tensors['adapter.0'].reshape(4)
    save_file(tensors,str(file));m=json.loads((folder/'manifest.json').read_bytes());m['tensor_specs']['adapter.0']['shape']=[4]
    m['tensor_bytes']=file.stat().st_size;m['tensor_sha256']=hashlib.sha256(file.read_bytes()).hexdigest()
    m['checkpoint_digest']=c.digest({k:v for k,v in m.items()if k!='checkpoint_digest'});(folder/'manifest.json').write_bytes(c.packed(m))
    before=parameter.detach().clone();scheduler_before=deepcopy(scheduler.state_dict());optimizer_before=deepcopy(optimizer.state_dict())
    torch_before=torch.get_rng_state();python_before=random.getstate();numpy_before=np.random.get_state()
    with pytest.raises(c.CheckpointError):c.restore(folder,adapter_params={'a':parameter},optimizer=optimizer,scheduler=scheduler,config=config())
    assert torch.equal(parameter,before)and scheduler.state_dict()==scheduler_before and optimizer.state_dict()==optimizer_before
    assert torch.equal(torch.get_rng_state(),torch_before)and random.getstate()==python_before
    numpy_after=np.random.get_state();assert numpy_after[0]==numpy_before[0]and np.array_equal(numpy_after[1],numpy_before[1])and numpy_after[2:]==numpy_before[2:]
