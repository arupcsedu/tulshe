"""Expanded binding controls; fixtures establish no native/quality claim."""
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest

from ml.ltx_lab import campaign
from . import private_ltx_profile as p
from .private_ltx_adapter import (FusionAudit, binding_policy, inspect_binding,
                                  structural_policy, validate_application)
from .test_private_ltx_adapter import _safe_file
from .test_private_ltx import protocol


def fixture_files(tmp_path, rank, scope):
    recipe=campaign.recipe({'rank':rank,'modules':scope})
    targets=campaign.target_names(48,scope)
    factors={}
    for target in targets:
        factors['diffusion_model.'+target+'.lora_A.weight']=([rank,2],'F32')
        factors['diffusion_model.'+target+'.lora_B.weight']=([2,rank],'F32')
    model={'model.diffusion_model.'+target+'.weight':([2,2],'BF16')for target in targets}
    adapter=tmp_path/'adapter.safetensors';base=tmp_path/'base.safetensors'
    _safe_file(adapter,factors,materialize=True);_safe_file(base,model,materialize=False)
    from .private_ltx_adapter import base as pins
    manifest={'schema_version':'ltx-kubric-adapter-v1','format':'upstream-Comfy-diffusion_model-lora_A-B-weight',
              'recipe':recipe,'recipe_digest':p.digest(recipe),'targets':sorted(targets),
              'alpha':rank,'adapter_scale':1.0,'base':pins.snapshot_manifest(),
              'adapter_sha256':p.file_sha(adapter)}
    return SimpleNamespace(adapter=adapter,base=base,manifest=manifest,factors=factors)


@pytest.mark.parametrize('rank',[4,8,16])
@pytest.mark.parametrize('scope,count',[('outer_qv',16),('outer_qkvo',32),('all_qkvo',384)])
def test_manifest_explicitly_binds_every_supported_factor(tmp_path,rank,scope,count):
    f=fixture_files(tmp_path,rank,scope)
    value=inspect_binding(f.adapter,f.base,expected_adapter_sha256=p.file_sha(f.adapter),
                          manifest=f.manifest,verify_upstream=False)
    assert value['rank']==rank and value['target_count']==count
    assert value['factor_tensor_count']==len(value['factor_sha256'])==2*count
    assert value['binding_version']==2 and value['adapter_manifest_digest']==p.digest(f.manifest)
    assert len(structural_policy(value)[1])==count
    assert value['quality_qualified']is False


@pytest.mark.parametrize('change',[
    lambda m:m.update(alpha=8),
    lambda m:m.update(adapter_scale=.5),
    lambda m:m.update(recipe_digest='a'*64),
    lambda m:m['targets'].pop(),
    lambda m:m['targets'].__setitem__(0,'transformer_blocks.12.attn1.to_q'),
    lambda m:m['recipe'].update(rank=True),
    lambda m:m.update(base={}),
])
def test_declared_recipe_cannot_expand_or_substitute_scope(tmp_path,change):
    f=fixture_files(tmp_path,16,'outer_qkvo');change(f.manifest)
    with pytest.raises(p.MediaError,match='MANIFEST'):binding_policy(f.manifest)


def test_header_without_manifest_still_uses_legacy_closed_profile(tmp_path):
    f=fixture_files(tmp_path,8,'outer_qv')
    with pytest.raises(p.MediaError):
        inspect_binding(f.adapter,f.base,expected_adapter_sha256=p.file_sha(f.adapter),verify_upstream=False)


def test_changed_factor_shape_or_private_manifest_is_rejected(tmp_path):
    f=fixture_files(tmp_path,8,'outer_qkvo')
    f.factors[next(iter(f.factors))]=([4,2],'F32')
    _safe_file(f.adapter,f.factors,materialize=True);f.manifest['adapter_sha256']=p.file_sha(f.adapter)
    with pytest.raises((p.MediaError,ValueError)):
        inspect_binding(f.adapter,f.base,expected_adapter_sha256=p.file_sha(f.adapter),
                        manifest=f.manifest,verify_upstream=False)


def test_actual_upstream_expanded_fusion_is_complete_in_both_stages(tmp_path):
    torch=pytest.importorskip('torch');pytest.importorskip('ltx_core.loader.lora')
    from ltx_core.loader.lora import LoRAFuser,FLOAT_FUSE_RULE
    f=fixture_files(tmp_path,8,'outer_qkvo')
    structural=inspect_binding(f.adapter,f.base,expected_adapter_sha256=p.file_sha(f.adapter),
                               manifest=f.manifest,verify_upstream=True,upstream_root='/opt/ltx-src')
    targets=[name+'.weight'for name in campaign.target_names(48,'outer_qkvo')]
    values={};bindings={}
    for target in targets:
        a=target.removesuffix('.weight')+'.lora_A.weight';b=target.removesuffix('.weight')+'.lora_B.weight'
        values[a]=torch.ones((8,2));values[b]=torch.ones((2,8));bindings[target]=SimpleNamespace(a=a,b=b)
    structural['factor_sha256']={name:hashlib.sha256(tensor.contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()for name,tensor in values.items()}
    distilled=tmp_path/'distilled.safetensors'
    adapter=SimpleNamespace(load_mapping=SimpleNamespace(paths=(f.adapter,)),strength=1.0,bindings=bindings)
    refinement=SimpleNamespace(load_mapping=SimpleNamespace(paths=(distilled,)),strength=1.0,bindings=bindings)
    clean={target:torch.zeros((2,2),dtype=torch.bfloat16)for target in targets}
    metadata={name:(v.shape,v.dtype)for name,v in clean.items()}
    spec=SimpleNamespace(clean=SimpleNamespace(unit=SimpleNamespace(metadata=metadata)),fuse_rule=FLOAT_FUSE_RULE,loras=(adapter,))
    audit=FusionAudit(f.adapter,distilled,structural).install()
    try:
        fuser=LoRAFuser();dest={name:torch.zeros_like(v)for name,v in clean.items()}
        fuser.patch_into(spec,clean,(SimpleNamespace(tensors=values),),dest)
        assert all(torch.equal(v,torch.full_like(v,8))for v in dest.values())
        with pytest.raises(p.MediaError):audit.receipt()
        spec.loras=(adapter,refinement)
        zeros=SimpleNamespace(tensors={name:torch.zeros_like(v)for name,v in values.items()})
        fused=fuser.patch(spec,clean,(SimpleNamespace(tensors=values),zeros))
        assert all(torch.equal(v,torch.full_like(v,8))for v in fused.values())
        value={**audit.receipt(),'variant':'candidate','native_pipeline_completed':True,
               'additional_lora_count':1,'private_adapter_applied':True}
        validate_application(value,variant='candidate',adapter_sha256=p.file_sha(f.adapter))
        damaged=deepcopy(value);damaged['stages']['stage_2']['targets'].pop()
        with pytest.raises(p.MediaError):validate_application(damaged,variant='candidate',adapter_sha256=p.file_sha(f.adapter))
        assert not torch.cuda.is_initialized()
    finally:audit.restore()


@pytest.mark.parametrize('value',[True,False,1,2,3,5,'0',0.0,None])
def test_only_two_declared_physical_devices_are_supported(value):
    with pytest.raises(p.MediaError):p.physical_device(value)


def test_signed_context_and_launch_must_bind_the_same_gpu(protocol):
    body=deepcopy(protocol.body);body['context']['physical_device']=0
    launch={**protocol.launch,'physical_device':0}
    assert p.validate_envelope(p.signed(body,protocol.key),launch,protocol.key.public_key(),now=protocol.at)['context']['physical_device']==0
    with pytest.raises(p.MediaError,match='DEVICE_CHANGED'):
        p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key(),now=protocol.at)
    assert p.health(launch,ready=True)['physical_device']==0
    assert p.cell(0)=='private-ltx-eval-gpu0' and p.port(0)==18129 and p.lock(0)=='/shared/gpu0.lock'
    assert p.cell(4)==p.CELL and p.port(4)==p.PORT


def test_only_explicit_private_namespace_can_use_story_binding_on_gpu0(monkeypatch):
    from .story_ltx_binding import placement_environment
    expected={'TULSHE_GPU_PROFILE':'two-a100','TULSHE_STORY_PHYSICAL_DEVICE':'0',
              'CUDA_VISIBLE_DEVICES':'0','TULSHE_STORY_RESOURCE_POOL_ID':'gpu-image',
              'TULSHE_MEDIA_GPU_LOCK':'/shared/gpu0.lock','HF_HUB_OFFLINE':'1',
              'TRANSFORMERS_OFFLINE':'1','NVIDIA_VISIBLE_DEVICES':'void',
              'TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE':'0'}
    for key,value in expected.items():monkeypatch.setenv(key,value)
    assert placement_environment()['TULSHE_STORY_PHYSICAL_DEVICE']=='0'
    for key,wrong in [('NVIDIA_VISIBLE_DEVICES','4'),('TULSHE_MEDIA_GPU_LOCK','/shared/gpu4.lock'),
                       ('TULSHE_STORY_RESOURCE_POOL_ID','gpu-media')]:
        monkeypatch.setenv(key,wrong)
        with pytest.raises(p.MediaError):placement_environment()
        monkeypatch.setenv(key,expected[key])
    monkeypatch.delenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')
    with pytest.raises(p.MediaError):placement_environment()


@pytest.mark.parametrize('selected,visible',[(None,'4'),(None,'void'),('0','0'),('0','void'),('4','4'),('4','void')])
def test_real_filtered_child_environment_keeps_its_exact_private_placement(tmp_path,monkeypatch,selected,visible):
    import os
    from unittest.mock import patch
    from . import story_ltx_binding as binding
    device='4'if selected is None else selected
    if selected is None:monkeypatch.delenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE',raising=False)
    else:monkeypatch.setenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE',selected)
    expected={'TULSHE_GPU_PROFILE':'two-a100','TULSHE_STORY_PHYSICAL_DEVICE':device,
        'CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':visible,
        'TULSHE_STORY_RESOURCE_POOL_ID':'gpu-image'if device=='0'else'gpu-media',
        'TULSHE_MEDIA_GPU_LOCK':'/shared/gpu'+device+'.lock','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
    for key,value in expected.items():monkeypatch.setenv(key,value)
    monkeypatch.setenv('UNRELATED_PROVIDER_CREDENTIAL','synthetic-never-forward')
    instance=binding.NativeLTXStoryBinding({'model_path':str(tmp_path/'models'),'source_path':str(tmp_path/'source'),
        'checkpoint_digest':binding.pins.CHECKPOINT_DIGEST,'component_files':binding.pins.COMPONENT_FILES,
        'max_execution_seconds':600})
    child=instance._environment()
    assert child.get('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')==selected
    assert 'UNRELATED_PROVIDER_CREDENTIAL'not in child
    # Exercise the real child-side check after the real parent whitelist. The
    # old code passed the parent check but silently dropped its GPU0 selector.
    with patch.dict(os.environ,child,clear=True):
        assert binding.placement_environment()['TULSHE_STORY_PHYSICAL_DEVICE']==device


def test_gpu0_private_execution_refuses_to_evict_any_resident_profile(tmp_path):
    from .test_private_ltx import _custody_world
    from . import private_ltx_client as client
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    # Existing GPU4 Story stays unrelated; the explicit GPU0 peer is separate.
    gpu.CELLS['research0']=SimpleNamespace(device=0)
    gpu.CELLS[p.cell(0)]=SimpleNamespace(device=0,free_mib=73728)
    deployed['cells']['research0']=deployed['cells']['story-ltx']
    with pytest.raises(p.MediaError,match='PRIOR_CUSTODY_MISSING'):
        client._previous(gpu,docker,deployed,device=0)
    assert calls==[]
    del deployed['cells']['research0']
    assert client._previous(gpu,docker,deployed,device=0)is None
    assert calls==[]


def _campaign_scope(seed=43,kind='adapter-pair'):
    return {'schema_version':'ltx-scientific-pair-scope-v1','run_id':'run-one','attempt_id':'attempt-one',
            'campaign_pair_id':'pair-one','comparison_id':'S02','sample_id':'validation-scene-one',
            'seed':seed,'matrix_digest':'d'*64,'control_kind':kind}


def test_only_signed_campaign_scope_extends_legacy_seed_profile(protocol):
    body=deepcopy(protocol.body);body['parameters']['seed']=43
    with pytest.raises(p.MediaError,match='BOUNDED_PROFILE'):
        p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key(),now=protocol.at)
    body['campaign_scope']=_campaign_scope()
    assert p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key(),now=protocol.at)['parameters']['seed']==43
    signed=p.signed(body,protocol.key);signed['campaign_scope']['sample_id']='a-different-scene'
    with pytest.raises(p.MediaError,match='SIGNATURE'):
        p.validate_envelope(signed,protocol.launch,protocol.key.public_key(),now=protocol.at)


@pytest.mark.parametrize('change',[{'seed':True},{'seed':-1},{'seed':2147483648},
                                 {'seed':44},{'matrix_digest':'unbound'},{'run_id':''},
                                 {'extra':'untrusted'},{'control_kind':'base-only'}])
def test_scientific_scope_never_changes_its_frozen_seed_or_admits_a_candidate_to_base_only(protocol,change):
    body=deepcopy(protocol.body);body['parameters']['seed']=43;body['campaign_scope']={**_campaign_scope(),**change}
    with pytest.raises(p.MediaError):
        p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key(),now=protocol.at)


def test_base_only_scope_can_only_admit_an_unmodified_baseline_variant(protocol):
    body=deepcopy(protocol.body);body['parameters']['seed']=0;body['context']['variant']='baseline'
    body['campaign_scope']=_campaign_scope(0,'base-only')
    assert p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key(),now=protocol.at)['context']['variant']=='baseline'
