"""Strict S00 LoRA binding and actual-fusion audit for the pinned upstream.

Header inspection reads less than 1MB of the 42GB base. It is separate from the
full snapshot-hash gate. Native audit hooks observe the real upstream fuser;
they neither alter its tensors nor silently accept dropped adapter targets.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct

from . import private_ltx_profile as p
from . import conditioned_ltx_profile as base

TARGETS=tuple(f'transformer_blocks.{block}.attn{attention}.to_{projection}.weight'
              for block in (0,1,46,47)for attention in (1,2)for projection in ('q','v'))
UPSTREAM_FILES=(
    'packages/ltx-core/src/ltx_core/loader/lora.py',
    'packages/ltx-core/src/ltx_core/loader/units.py',
    'packages/ltx-core/src/ltx_core/loader/simple_builder.py',
    'packages/ltx-core/src/ltx_core/loader/sd_ops.py',
    'packages/ltx-core/src/ltx_core/model/transformer/model_configurator.py',
    'packages/ltx-pipelines/src/ltx_pipelines/ti2vid_two_stages.py',
    'packages/ltx-pipelines/src/ltx_pipelines/utils/args.py',
)


def header(path):
    path=Path(path).absolute()
    p.require(path.resolve()==path and path.is_file(),'PRIVATE_LTX_ADAPTER_HEADER')
    with path.open('rb')as stream:
        prefix=stream.read(8);p.require(len(prefix)==8,'PRIVATE_LTX_ADAPTER_HEADER')
        size=struct.unpack('<Q',prefix)[0]
        p.require(0<size<=8*1024**2 and size+8<path.stat().st_size,'PRIVATE_LTX_ADAPTER_HEADER')
        raw=stream.read(size);p.require(len(raw)==size,'PRIVATE_LTX_ADAPTER_HEADER')
    value=json.loads(raw)
    p.require(type(value)is dict,'PRIVATE_LTX_ADAPTER_HEADER')
    return value,8+size,hashlib.sha256(prefix+raw).hexdigest()


def inspect_binding(adapter_path,base_path,*,expected_adapter_sha256,upstream_root=None,verify_upstream=True):
    """Reject every unmatched factor/shape using the actual upstream mappings."""
    adapter_path=Path(adapter_path).absolute();base_path=Path(base_path).absolute()
    p.require(p.file_sha(adapter_path)==expected_adapter_sha256,'PRIVATE_LTX_ADAPTER_CHANGED')
    factors,offset,adapter_header=header(adapter_path);model,_,base_header=header(base_path)
    if verify_upstream:
        from ltx_core.loader.sd_ops import LTXV_LORA_COMFY_RENAMING_MAP
        from ltx_core.model.transformer.model_configurator import LTXV_MODEL_COMFY_RENAMING_MAP
        from ltx_core.loader.units import factor_pairs
        map_factor=LTXV_LORA_COMFY_RENAMING_MAP.apply_to_key
        map_model=LTXV_MODEL_COMFY_RENAMING_MAP.apply_to_key
    else:
        # Explicit synthetic CPU unit-control mode. Runtime always uses the
        # actual pinned upstream operations above, not these fixture functions.
        map_factor=lambda name:name.replace('diffusion_model.','')
        map_model=lambda name:name.removeprefix('model.diffusion_model.')if name.startswith('model.diffusion_model.')else None
        def factor_pairs(keys):
            result={}
            for name in keys:
                for letter in ('A','B'):
                    suffix='.lora_'+letter+'.weight'
                    if name.endswith(suffix):result.setdefault(name.removesuffix(suffix)+'.weight',{})[letter.lower()]=name
            p.require(all(set(pair)=={'a','b'}for pair in result.values()),'PRIVATE_LTX_ADAPTER_PAIR')
            from types import SimpleNamespace
            return {target:SimpleNamespace(**pair)for target,pair in result.items()}
    mapped={};raw_names={}
    for name,row in factors.items():
        if name=='__metadata__':continue
        p.require(name.startswith('diffusion_model.')and name.endswith(('.lora_A.weight','.lora_B.weight'))
                  and type(row)is dict and row.get('dtype')=='F32','PRIVATE_LTX_ADAPTER_FACTOR')
        converted=map_factor(name)
        p.require(converted is not None and converted not in mapped,'PRIVATE_LTX_ADAPTER_FACTOR')
        mapped[converted]=row;raw_names[converted]=name
    p.require(len(mapped)==32,'PRIVATE_LTX_ADAPTER_FACTOR_COUNT')
    pairs=factor_pairs(mapped)
    p.require(set(pairs)==set(TARGETS),'PRIVATE_LTX_ADAPTER_TARGETS')
    model_mapped={map_model(name):row for name,row in model.items()if name!='__metadata__'and map_model(name)is not None}
    records=[];hashes={}
    with adapter_path.open('rb')as stream:
        for target in TARGETS:
            pair=pairs[target];a=mapped[pair.a];b=mapped[pair.b];weight=model_mapped.get(target)
            p.require(weight is not None and weight.get('dtype')=='BF16'
                      and a.get('shape')==[4,4096]and b.get('shape')==[4096,4]
                      and weight.get('shape')==[4096,4096], 'PRIVATE_LTX_ADAPTER_TARGET_SHAPE')
            for key,row in [(pair.a,a),(pair.b,b)]:
                span=row.get('data_offsets')
                p.require(type(span)is list and len(span)==2 and all(type(n)is int for n in span)
                          and 0<=span[0]<span[1]<=adapter_path.stat().st_size-offset
                          and span[1]-span[0]==65536,'PRIVATE_LTX_ADAPTER_FACTOR_SPAN')
                stream.seek(offset+span[0]);data=stream.read(span[1]-span[0])
                p.require(len(data)==65536,'PRIVATE_LTX_ADAPTER_FACTOR_SPAN');hashes[key]=hashlib.sha256(data).hexdigest()
            records.append({'target':target,'a':pair.a,'b':pair.b,'a_shape':a['shape'],'b_shape':b['shape'],
                            'base_shape':weight['shape'],'base_dtype':weight['dtype']})
    source={}
    if upstream_root is not None:
        root=Path(upstream_root).absolute()
        source={name:p.file_sha(root/name)for name in UPSTREAM_FILES}
    return {'schema_version':'ltx-private-adapter-binding-v1','adapter_sha256':expected_adapter_sha256,
        'adapter_header_sha256':adapter_header,'base_header_sha256':base_header,
        'base_transformer_sha256':next(row['sha256']for row in base.FILES if row['path']==base.COMPONENT_FILES['transformer']),
        'base_revision':base.UPSTREAM_REVISION,'native_source_revision':base.NATIVE_SOURCE_REVISION,
        'target_count':16,'factor_tensor_count':32,'rank':4,'targets':records,'factor_sha256':hashes,
        'unmatched_factors':[],'upstream_mapping_verified':verify_upstream,'upstream_sources':source,
        'full_base_file_hash_gate':'required-separately-before-execution','quality_qualified':False}


class FusionAudit:
    """Observe real factor loading and written BF16 weights in both stages."""
    def __init__(self,adapter_path,distilled_path,structural):
        self.adapter=Path(adapter_path).resolve();self.distilled=Path(distilled_path).resolve()
        self.structural=structural;self.loaded={'stage_1':set(),'stage_2':set()}
        self.written={'stage_1':set(),'stage_2':set()};self.calls={'stage_1':0,'stage_2':0}
        self.originals={}

    def selected(self,adapters):
        private=[];has_distilled=False
        for index,adapter in enumerate(adapters):
            paths={Path(path).resolve()for path in adapter.load_mapping.paths}
            if self.adapter in paths:
                p.require(paths=={self.adapter}and adapter.strength==1.0,'PRIVATE_LTX_ADAPTER_STRENGTH')
                private.append((index,adapter))
            if self.distilled in paths:has_distilled=True
        p.require(len(private)<=1,'PRIVATE_LTX_ADAPTER_DUPLICATE')
        return ('stage_2'if has_distilled else'stage_1'),private

    def install(self):
        from ltx_core.loader.lora import LoRAFuser
        import torch
        audit=self
        self.originals={name:getattr(LoRAFuser,name)for name in ['_delta','patch','patch_into']}
        def delta(fuser,key,weight,rule,adapters,factors):
            stage,selected=audit.selected(adapters)
            for index,adapter in selected:
                pair=adapter.bindings.get(key)
                if pair is None:continue
                p.require(key in TARGETS,'PRIVATE_LTX_ADAPTER_UNEXPECTED_TARGET')
                for name in [pair.a,pair.b]:
                    value=factors[index].tensors[name]
                    p.require(not value.is_meta and value.dtype==torch.float32,'PRIVATE_LTX_ADAPTER_LOADED_DTYPE')
                    raw=value.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()
                    p.require(hashlib.sha256(raw).hexdigest()==audit.structural['factor_sha256'].get(name),
                              'PRIVATE_LTX_ADAPTER_LOADED_BYTES')
                    audit.loaded[stage].add(name)
            return audit.originals['_delta'](fuser,key,weight,rule,adapters,factors)
        def record(spec,keys):
            stage,selected=audit.selected(spec.loras)
            for _,adapter in selected:
                touched=set(adapter.bindings)&set(keys)
                p.require(touched<=set(TARGETS),'PRIVATE_LTX_ADAPTER_UNEXPECTED_TARGET')
                audit.written[stage].update(touched);audit.calls[stage]+=bool(touched)
        def patch(fuser,spec,clean,factors):
            value=audit.originals['patch'](fuser,spec,clean,factors);record(spec,value);return value
        def patch_into(fuser,spec,clean,factors,dst):
            value=audit.originals['patch_into'](fuser,spec,clean,factors,dst);record(spec,value);return value
        LoRAFuser._delta=delta;LoRAFuser.patch=patch;LoRAFuser.patch_into=patch_into
        return self

    def restore(self):
        from ltx_core.loader.lora import LoRAFuser
        for name,method in self.originals.items():setattr(LoRAFuser,name,method)

    def receipt(self):
        for stage in ['stage_1','stage_2']:
            p.require(self.written[stage]==set(TARGETS)and self.loaded[stage]==set(self.structural['factor_sha256']),
                      'PRIVATE_LTX_ADAPTER_NOT_APPLIED_BOTH_STAGES')
        return {'schema_version':'ltx-private-adapter-application-v1',
            'adapter_sha256':self.structural['adapter_sha256'],'structural_digest':p.digest(self.structural),
            'structural':self.structural,'adapter_strength':1.0,'actual_fuser_observed':True,
            'stages':{stage:{'target_count':len(self.written[stage]),'factor_tensor_count':len(self.loaded[stage]),
                'targets':sorted(self.written[stage]),'patch_calls':self.calls[stage]}
                for stage in ['stage_1','stage_2']},'quality_qualified':False}


def validate_application(value,*,variant,adapter_sha256):
    p.require(type(value)is dict and value.get('schema_version')=='ltx-private-adapter-application-v1'
              and value.get('native_pipeline_completed')is True and value.get('variant')==variant,
              'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    if variant=='baseline':
        p.require(value.get('adapter_sha256')is None and type(value.get('additional_lora_count'))is int
                  and value['additional_lora_count']==0
                  and value.get('private_adapter_applied')is False,'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
        return value
    structural=value.get('structural',{})
    p.require(value.get('adapter_sha256')==adapter_sha256 and value.get('actual_fuser_observed')is True
              and value.get('adapter_strength')==1.0 and value.get('private_adapter_applied')is True
              and value.get('additional_lora_count')==1
              and structural.get('adapter_sha256')==adapter_sha256
              and structural.get('upstream_mapping_verified')is True
              and value.get('structural_digest')==p.digest(structural)
              and structural.get('target_count')==16 and structural.get('factor_tensor_count')==32
              and structural.get('unmatched_factors')==[],'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    factors={target.removesuffix('.weight')+'.lora_'+letter+'.weight'for target in TARGETS for letter in ['A','B']}
    p.require(structural.get('rank')==4 and structural.get('base_revision')==base.UPSTREAM_REVISION
              and structural.get('native_source_revision')==base.NATIVE_SOURCE_REVISION
              and structural.get('base_transformer_sha256')==next(row['sha256']for row in base.FILES if row['path']==base.COMPONENT_FILES['transformer'])
              and type(structural.get('factor_sha256'))is dict and set(structural['factor_sha256'])==factors
              and all(type(item)is str and p.SHA.fullmatch(item)for item in structural['factor_sha256'].values())
              and type(structural.get('upstream_sources'))is dict and set(structural['upstream_sources'])==set(UPSTREAM_FILES)
              and all(type(item)is str and p.SHA.fullmatch(item)for item in structural['upstream_sources'].values())
              and all(type(structural.get(key))is str and p.SHA.fullmatch(structural[key])for key in ['adapter_header_sha256','base_header_sha256']),
              'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    for stage in ['stage_1','stage_2']:
        item=value.get('stages',{}).get(stage,{})
        p.require(item.get('target_count')==16 and item.get('factor_tensor_count')==32
                  and item.get('targets')==sorted(TARGETS)and type(item.get('patch_calls'))is int
                  and item['patch_calls']>0,'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    return value
