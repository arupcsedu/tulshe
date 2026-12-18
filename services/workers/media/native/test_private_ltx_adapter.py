"""CPU structural and actual-upstream fuser controls; never a GPU claim."""
from copy import deepcopy
import hashlib
import json
import struct
from types import SimpleNamespace

import pytest

from . import private_ltx_profile as p
from .private_ltx_adapter import TARGETS,FusionAudit,inspect_binding,validate_application


def _safe_file(path,rows,*,materialize):
    offset=0;header={}
    for name,(shape,dtype)in rows.items():
        count=1
        for width in shape:count*=width
        size=count*(4 if dtype=='F32'else 2)
        header[name]={'shape':shape,'dtype':dtype,'data_offsets':[offset,offset+size]};offset+=size
    raw=json.dumps(header,separators=(',',':')).encode();raw+=b' '*((-len(raw))%8)
    with path.open('wb')as stream:
        stream.write(struct.pack('<Q',len(raw))+raw)
        if materialize:stream.write(b'\0'*offset)
        else:stream.truncate(8+len(raw)+offset) # Sparse header fixture, no 512MB allocation.
    path.chmod(0o600)


@pytest.fixture
def headers(tmp_path):
    factors={}
    for target in TARGETS:
        prefix='diffusion_model.'+target.removesuffix('.weight')
        factors[prefix+'.lora_A.weight']=([4,4096],'F32')
        factors[prefix+'.lora_B.weight']=([4096,4],'F32')
    model={'model.diffusion_model.'+target:([4096,4096],'BF16')for target in TARGETS}
    adapter=tmp_path/'adapter.safetensors';base=tmp_path/'base.safetensors'
    _safe_file(adapter,factors,materialize=True);_safe_file(base,model,materialize=False)
    return SimpleNamespace(adapter=adapter,base=base,factors=factors,model=model)


def test_structural_header_control_covers_all_factors_without_loading_base(headers):
    result=inspect_binding(headers.adapter,headers.base,expected_adapter_sha256=p.file_sha(headers.adapter),verify_upstream=False)
    assert result['target_count']==16 and result['factor_tensor_count']==32 and result['unmatched_factors']==[]
    assert len(result['factor_sha256'])==32 and result['upstream_mapping_verified']is False


def test_structural_header_rejects_target_upstream_would_silently_ignore(headers):
    del headers.model['model.diffusion_model.'+TARGETS[-1]]
    _safe_file(headers.base,headers.model,materialize=False)
    with pytest.raises(p.MediaError,match='TARGET_SHAPE'):
        inspect_binding(headers.adapter,headers.base,expected_adapter_sha256=p.file_sha(headers.adapter),verify_upstream=False)


def test_structural_header_rejects_wrong_rank_or_mismatched_base_shape(headers):
    key=next(iter(headers.factors));headers.factors[key]=([8,4096],'F32')
    _safe_file(headers.adapter,headers.factors,materialize=True)
    with pytest.raises(p.MediaError):inspect_binding(headers.adapter,headers.base,expected_adapter_sha256=p.file_sha(headers.adapter),verify_upstream=False)


def _fuser_fixture(tmp_path):
    torch=pytest.importorskip('torch')
    pytest.importorskip('ltx_core.loader.lora')
    from .test_private_ltx import synthetic_application
    private=tmp_path/'private.safetensors';distilled=tmp_path/'distilled.safetensors'
    values={};bindings={}
    for target in TARGETS:
        prefix=target.removesuffix('.weight');a=prefix+'.lora_A.weight';b=prefix+'.lora_B.weight'
        values[a]=torch.ones((1,2),dtype=torch.float32);values[b]=torch.ones((2,1),dtype=torch.float32)
        bindings[target]=SimpleNamespace(a=a,b=b)
    structural=synthetic_application('a'*64)['structural']
    structural['factor_sha256']={name:hashlib.sha256(tensor.contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()for name,tensor in values.items()}
    adapter=SimpleNamespace(load_mapping=SimpleNamespace(paths=(private,)),strength=1.0,bindings=bindings)
    refinement=SimpleNamespace(load_mapping=SimpleNamespace(paths=(distilled,)),strength=1.0,bindings=bindings)
    clean={target:torch.zeros((2,2),dtype=torch.bfloat16)for target in TARGETS}
    return SimpleNamespace(torch=torch,private=private,distilled=distilled,values=values,structural=structural,
        adapter=adapter,refinement=refinement,clean=clean)


def test_actual_upstream_fuser_observer_records_both_applied_stages_on_cpu(tmp_path):
    fixture=_fuser_fixture(tmp_path);torch=fixture.torch
    from ltx_core.loader.lora import LoRAFuser,FLOAT_FUSE_RULE
    audit=FusionAudit(fixture.private,fixture.distilled,fixture.structural).install()
    try:
        fuser=LoRAFuser();metadata={key:(tensor.shape,tensor.dtype)for key,tensor in fixture.clean.items()}
        spec=SimpleNamespace(clean=SimpleNamespace(unit=SimpleNamespace(metadata=metadata)),
            fuse_rule=FLOAT_FUSE_RULE,loras=(fixture.adapter,))
        destination={key:torch.zeros_like(value)for key,value in fixture.clean.items()}
        assert fuser.patch_into(spec,fixture.clean,(SimpleNamespace(tensors=fixture.values),),destination)==frozenset(TARGETS)
        assert all(torch.equal(value,torch.ones_like(value))for value in destination.values())
        with pytest.raises(p.MediaError):audit.receipt() # Stage2 has not run.
        spec.loras=(fixture.adapter,fixture.refinement)
        zero=SimpleNamespace(tensors={key:torch.zeros_like(value)for key,value in fixture.values.items()})
        refined=fuser.patch(spec,fixture.clean,(SimpleNamespace(tensors=fixture.values),zero))
        assert all(torch.equal(value,torch.ones_like(value))for value in refined.values())
        value={**audit.receipt(),'variant':'candidate','native_pipeline_completed':True,
            'additional_lora_count':1,'private_adapter_applied':True}
        validate_application(value,variant='candidate',adapter_sha256='a'*64)
        assert not torch.cuda.is_initialized()
    finally:audit.restore()


def test_actual_upstream_fuser_rejects_changed_loaded_factor_or_strength(tmp_path):
    fixture=_fuser_fixture(tmp_path);torch=fixture.torch
    from ltx_core.loader.lora import LoRAFuser,FLOAT_FUSE_RULE
    audit=FusionAudit(fixture.private,fixture.distilled,fixture.structural).install()
    try:
        fuser=LoRAFuser();metadata={key:(tensor.shape,tensor.dtype)for key,tensor in fixture.clean.items()}
        spec=SimpleNamespace(clean=SimpleNamespace(unit=SimpleNamespace(metadata=metadata)),
            fuse_rule=FLOAT_FUSE_RULE,loras=(fixture.adapter,))
        changed={key:value.clone()for key,value in fixture.values.items()};changed[next(iter(changed))].add_(1)
        with pytest.raises(p.MediaError,match='LOADED_BYTES'):
            fuser.patch(spec,fixture.clean,(SimpleNamespace(tensors=changed),))
        fixture.adapter.strength=.5
        with pytest.raises(p.MediaError,match='STRENGTH'):
            fuser.patch(spec,fixture.clean,(SimpleNamespace(tensors=fixture.values),))
        assert not torch.cuda.is_initialized()
    finally:audit.restore()


@pytest.mark.parametrize('mutation',[
    lambda value:value['stages']['stage_2'].update(target_count=15),
    lambda value:value['stages']['stage_1'].update(factor_tensor_count=30),
    lambda value:value.update(adapter_strength=.5),
    lambda value:value.update(actual_fuser_observed=False),
])
def test_application_receipt_never_accepts_missing_stage_or_unapplied_factors(mutation):
    from .test_private_ltx import synthetic_application
    value=synthetic_application('a'*64);mutation(value)
    with pytest.raises(p.MediaError):validate_application(value,variant='candidate',adapter_sha256='a'*64)
