"""Exact campaign LoRA binding and actual-fusion audit for the pinned upstream.

Header inspection reads less than 1MB of the 42GB base. It is separate from the
full snapshot-hash gate. Native audit hooks observe the real upstream fuser;
they neither alter its tensors nor silently accept dropped adapter targets.
"""
from __future__ import annotations

import hashlib
import json
import math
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


def binding_policy(manifest=None):
    """Legacy S00 stays closed; expanded scopes require their trained manifest."""
    if manifest is None:return 4,TARGETS,None
    from ml.ltx_lab import campaign
    p.require(type(manifest)is dict and type(manifest.get('recipe'))is dict,'PRIVATE_LTX_ADAPTER_MANIFEST')
    try:recipe=campaign.recipe(manifest['recipe'])
    except (ValueError,TypeError):p.require(False,'PRIVATE_LTX_ADAPTER_MANIFEST')
    targets=campaign.target_names(48,recipe['modules'])
    p.require(manifest.get('schema_version')=='ltx-kubric-adapter-v1'
              and manifest.get('format')=='upstream-Comfy-diffusion_model-lora_A-B-weight'
              and type(manifest.get('alpha'))is int and manifest['alpha']==recipe['rank']
              and type(manifest.get('adapter_scale'))is float and manifest['adapter_scale']==1.0
              and manifest.get('recipe_digest')==p.digest(recipe)
              and type(manifest.get('targets'))is list and len(manifest['targets'])==len(targets)
              and all(type(name)is str for name in manifest['targets'])
              and set(manifest['targets'])==set(targets)
              and manifest.get('base')==base.snapshot_manifest(),'PRIVATE_LTX_ADAPTER_MANIFEST')
    return recipe['rank'],tuple(name+'.weight'for name in targets),recipe


def structural_policy(value):
    p.require(type(value)is dict,'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    if value.get('binding_version')is None:return 4,TARGETS
    from ml.ltx_lab import campaign
    p.require(type(value.get('binding_version'))is int and value['binding_version']==2 and type(value.get('recipe'))is dict
              and type(value.get('adapter_manifest_digest'))is str
              and p.SHA.fullmatch(value['adapter_manifest_digest']),'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    try:recipe=campaign.recipe(value['recipe'])
    except (ValueError,TypeError):p.require(False,'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    targets=tuple(name+'.weight'for name in campaign.target_names(48,recipe['modules']))
    records=value.get('targets')
    p.require(type(records)is list and len(records)==len(targets)
              and {r.get('target')for r in records if type(r)is dict}==set(targets),
              'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    return recipe['rank'],targets


def inspect_binding(adapter_path,base_path,*,expected_adapter_sha256,upstream_root=None,verify_upstream=True,manifest=None):
    """Reject every unmatched factor/shape using the actual upstream mappings."""
    adapter_path=Path(adapter_path).absolute();base_path=Path(base_path).absolute()
    p.require(p.file_sha(adapter_path)==expected_adapter_sha256,'PRIVATE_LTX_ADAPTER_CHANGED')
    rank,targets,recipe=binding_policy(manifest)
    if manifest is not None:
        from services.model_lab.production import inspect_adapter
        p.require(manifest.get('adapter_sha256')==expected_adapter_sha256,'PRIVATE_LTX_ADAPTER_MANIFEST')
        inspect_adapter(adapter_path,manifest)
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
    p.require(len(mapped)==2*len(targets),'PRIVATE_LTX_ADAPTER_FACTOR_COUNT')
    pairs=factor_pairs(mapped)
    p.require(set(pairs)==set(targets),'PRIVATE_LTX_ADAPTER_TARGETS')
    model_mapped={map_model(name):row for name,row in model.items()if name!='__metadata__'and map_model(name)is not None}
    records=[];hashes={};spans=[]
    with adapter_path.open('rb')as stream:
        for target in targets:
            pair=pairs[target];a=mapped[pair.a];b=mapped[pair.b];weight=model_mapped.get(target)
            shape=weight.get('shape')if type(weight)is dict else None
            p.require(type(shape)is list and len(shape)==2 and all(type(n)is int and 0<n<=65536 for n in shape)
                      and weight.get('dtype')=='BF16'
                      and a.get('shape')==[rank,shape[1]]and b.get('shape')==[shape[0],rank]
                      and (manifest is not None or shape==[4096,4096]), 'PRIVATE_LTX_ADAPTER_TARGET_SHAPE')
            for key,row in [(pair.a,a),(pair.b,b)]:
                span=row.get('data_offsets')
                size=math.prod(row['shape'])*4
                p.require(type(span)is list and len(span)==2 and all(type(n)is int for n in span)
                          and 0<=span[0]<span[1]<=adapter_path.stat().st_size-offset
                          and span[1]-span[0]==size,'PRIVATE_LTX_ADAPTER_FACTOR_SPAN')
                stream.seek(offset+span[0]);data=stream.read(span[1]-span[0])
                p.require(len(data)==size,'PRIVATE_LTX_ADAPTER_FACTOR_SPAN');hashes[key]=hashlib.sha256(data).hexdigest();spans.append(span)
            records.append({'target':target,'a':pair.a,'b':pair.b,'a_shape':a['shape'],'b_shape':b['shape'],
                            'base_shape':weight['shape'],'base_dtype':weight['dtype']})
    source={}
    if upstream_root is not None:
        root=Path(upstream_root).absolute()
        source={name:p.file_sha(root/name)for name in UPSTREAM_FILES}
    spans.sort()
    p.require(spans[0][0]==0 and spans[-1][1]==adapter_path.stat().st_size-offset
              and all(a[1]==b[0]for a,b in zip(spans,spans[1:])),'PRIVATE_LTX_ADAPTER_FACTOR_SPAN')
    result={'schema_version':'ltx-private-adapter-binding-v1','adapter_sha256':expected_adapter_sha256,
        'adapter_header_sha256':adapter_header,'base_header_sha256':base_header,
        'base_transformer_sha256':next(row['sha256']for row in base.FILES if row['path']==base.COMPONENT_FILES['transformer']),
        'base_revision':base.UPSTREAM_REVISION,'native_source_revision':base.NATIVE_SOURCE_REVISION,
        'target_count':len(targets),'factor_tensor_count':2*len(targets),'rank':rank,'targets':records,'factor_sha256':hashes,
        'unmatched_factors':[],'upstream_mapping_verified':verify_upstream,'upstream_sources':source,
        'full_base_file_hash_gate':'required-separately-before-execution','quality_qualified':False}
    if manifest is not None:result.update(binding_version=2,recipe=recipe,adapter_manifest_digest=p.digest(manifest))
    return result


class FusionAudit:
    """Observe real factor loading and written BF16 weights in both stages."""
    def __init__(self,adapter_path,distilled_path,structural):
        self.adapter=Path(adapter_path).resolve();self.distilled=Path(distilled_path).resolve()
        self.structural=structural;self.loaded={'stage_1':set(),'stage_2':set()}
        _,self.targets=structural_policy(structural)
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
                p.require(key in audit.targets,'PRIVATE_LTX_ADAPTER_UNEXPECTED_TARGET')
                for name in [pair.a,pair.b]:
                    value=factors[index].tensors[name]
                    p.require(not value.is_meta and value.dtype==torch.float32
                              and bool(torch.isfinite(value).all()),'PRIVATE_LTX_ADAPTER_LOADED_DTYPE')
                    raw=value.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()
                    p.require(hashlib.sha256(raw).hexdigest()==audit.structural['factor_sha256'].get(name),
                              'PRIVATE_LTX_ADAPTER_LOADED_BYTES')
                    audit.loaded[stage].add(name)
            return audit.originals['_delta'](fuser,key,weight,rule,adapters,factors)
        def record(spec,keys):
            stage,selected=audit.selected(spec.loras)
            for _,adapter in selected:
                touched=set(adapter.bindings)&set(keys)
                p.require(touched<=set(audit.targets),'PRIVATE_LTX_ADAPTER_UNEXPECTED_TARGET')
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
            p.require(self.written[stage]==set(self.targets)and self.loaded[stage]==set(self.structural['factor_sha256']),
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
    rank,targets=structural_policy(structural)
    p.require(value.get('adapter_sha256')==adapter_sha256 and value.get('actual_fuser_observed')is True
              and value.get('adapter_strength')==1.0 and value.get('private_adapter_applied')is True
              and value.get('additional_lora_count')==1
              and structural.get('adapter_sha256')==adapter_sha256
              and structural.get('upstream_mapping_verified')is True
              and value.get('structural_digest')==p.digest(structural)
              and structural.get('target_count')==len(targets) and structural.get('factor_tensor_count')==2*len(targets)
              and structural.get('unmatched_factors')==[],'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    factors={target.removesuffix('.weight')+'.lora_'+letter+'.weight'for target in targets for letter in ['A','B']}
    p.require(structural.get('rank')==rank and structural.get('base_revision')==base.UPSTREAM_REVISION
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
        p.require(item.get('target_count')==len(targets) and item.get('factor_tensor_count')==2*len(targets)
                  and item.get('targets')==sorted(targets)and type(item.get('patch_calls'))is int
                  and item['patch_calls']>0,'PRIVATE_LTX_ADAPTER_APPLICATION_PROOF')
    return value
