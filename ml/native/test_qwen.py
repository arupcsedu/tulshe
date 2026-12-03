"""Host-only exact-profile and primitive adapter tests; no model/device imports."""
from copy import deepcopy
import hashlib,json,struct
import pytest
from . import qwen
from .profiles import NativeError,dataset_digest

def fixture():
    value=qwen.make_fixture();value['dataset_digest']=dataset_digest(value);return value

def adapter_bytes(change=None):
    header={};payload=bytearray()
    for target in qwen.TARGETS:
        for kind in('A','B'):
            shape=[2,4096]if kind=='A'else[8192 if target.endswith('q_proj')else 1024,2]
            start=len(payload);payload.extend(bytes(shape[0]*shape[1]*4))
            header[target+'.lora_'+kind]={'dtype':'F32','shape':shape,'data_offsets':[start,len(payload)]}
    if change:change(header,payload)
    raw=json.dumps(header,separators=(',',':')).encode();return struct.pack('<Q',len(raw))+raw+payload

def test_original_factory_has_disjoint_licensed_content_and_no_implicit_authority():
    value=qwen.make_fixture();assert value['license']=='CC0-1.0'and value['purpose']=='training'and value['production_data']is False
    with pytest.raises(NativeError):qwen.validate_dataset(value)
    value=fixture();assert qwen.validate_dataset(value)is value
    assert not set(row['id']for row in value['train'])&set(row['id']for row in value['evaluation'])

@pytest.mark.parametrize('update',[{'rights_approved':False},{'synthetic':False},{'purpose':'inference'},{'license':'unknown'},
    {'production_data':True},{'workspace_namespace':'../outside'},{'consent_required':True}])
def test_dataset_rights_and_namespace_denials_before_runtime_import(update):
    value=fixture();value.update(update);value['dataset_digest']=dataset_digest(value)
    with pytest.raises(NativeError):qwen.validate_dataset(value)

def test_changed_records_duplicate_splits_and_unbounded_text_are_rejected():
    for mutate in(lambda d:d['train'][0].update(text='Changed unsigned input'),
                  lambda d:d['evaluation'][0].update(text=d['train'][0]['text']),
                  lambda d:d['train'][0].update(text='x'*2049),
                  lambda d:d['train'][0].update(text='private\x00content')):
        value=fixture();mutate(value)
        if value['train'][0]['text']!='Changed unsigned input':value['dataset_digest']=dataset_digest(value)
        with pytest.raises(NativeError):qwen.validate_dataset(value)

@pytest.mark.parametrize('steps,rank,seed,maximum',[(True,2,42,300),(5,2,42,300),(4,4,42,300),(4,2,43,300),
    (4,2,42,float('inf')),(4,2,42,601),(4,2,42,True)])
def test_training_limits_are_closed(steps,rank,seed,maximum):
    with pytest.raises(NativeError):qwen._budget(steps,rank,seed,maximum)

def test_exact_checkpoint_geometry_excludes_mtp_and_has_rank_two_parameter_count(tmp_path):
    path=tmp_path/'adapter_model.safetensors';raw=adapter_bytes();path.write_bytes(raw)
    result=qwen.scan_adapter(path)
    assert len(qwen.TARGETS)==16 and result['tensor_count']==32 and result['parameters']==278528
    assert result['sha256']==hashlib.sha256(raw).hexdigest()
    assert all('.mtp.'not in target and target.startswith('model.language_model.layers.')for target in result['targets'])

@pytest.mark.parametrize('mutation',['shape','dtype','missing','extra-mtp','nan','overlap','trailing'])
def test_adapter_parser_rejects_corrupt_shapes_nonfinite_or_unbound_payload(tmp_path,mutation):
    def change(header,payload):
        key=next(iter(header))
        if mutation=='shape':header[key]['shape']=[4,2048]
        elif mutation=='dtype':header[key]['dtype']='BF16'
        elif mutation=='missing':header.pop(key)
        elif mutation=='extra-mtp':header['mtp.layers.0.self_attn.q_proj.lora_A']=deepcopy(header[key])
        elif mutation=='nan':payload[:4]=struct.pack('<f',float('nan'))
        elif mutation=='overlap':header[list(header)[1]]['data_offsets'][0]=0
        elif mutation=='trailing':payload.extend(b'unbound')
    path=tmp_path/'bad.safetensors';path.write_bytes(adapter_bytes(change))
    with pytest.raises(NativeError):qwen.scan_adapter(path)

def test_adapter_export_manifest_binds_tensor_bytes_and_exact_model(tmp_path):
    from .checkpoint import DIGEST_FIELDS
    folder=tmp_path/'adapter';folder.mkdir();file=folder/'adapter_model.safetensors';file.write_bytes(adapter_bytes());scan=qwen.scan_adapter(file)
    config={**{key:'a'*64 for key in DIGEST_FIELDS},**qwen.SPEC,'runtime_image_digest':'sha256:'+'b'*64,'rank':2,'alpha':4,'dropout':0,'targets':list(qwen.TARGETS)}
    value={'schema_version':'1.0.0','format':'named-lora-parameters-v1','config':config,'adapter_file':file.name,'adapter_sha256':scan['sha256'],'tensors':scan['tensors'],
        'checkpoint_digest':'c'*64,'quality_qualified':False,'production_eligible':False}
    path=folder/'adapter.json';path.write_text(json.dumps(value));assert qwen.read_adapter(folder)[1]==file
    value['config']['base_checkpoint_digest']='0'*64;path.write_text(json.dumps(value))
    with pytest.raises(NativeError):qwen.read_adapter(folder)

def test_infer_refuses_changed_artifact_before_loading_torch(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST','sha256:'+'a'*64)
    monkeypatch.setattr(qwen,'_bundle',lambda *args,**kwargs:pytest.fail('Invalid artifact reached model loading'))
    with pytest.raises(NativeError):qwen.infer(tmp_path,tmp_path/'missing','Bounded prompt',{'max_output_tokens':12})


@pytest.mark.skipif(not all(__import__('importlib.util',fromlist=['find_spec']).find_spec(name)is not None
    for name in('torch','transformers')),reason='Pinned CPU worker image verifies actual dependency import; host has no tensor libraries')
def test_cpu_conditional_generation_import_does_not_require_container_uid_in_passwd(tmp_path,monkeypatch):
    """Import-only regression for the actual Torch/Transformers initialization failure."""
    import getpass,pwd
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES','')
    monkeypatch.setenv('USER','tulshe-training');monkeypatch.setenv('LOGNAME','tulshe-training')
    monkeypatch.setenv('HOME',str(tmp_path/'home'));monkeypatch.setenv('HF_HOME',str(tmp_path/'hf'))
    monkeypatch.setenv('TORCHINDUCTOR_CACHE_DIR',str(tmp_path/'torchinductor'));monkeypatch.setenv('NUMBA_CACHE_DIR',str(tmp_path/'numba'))
    monkeypatch.setenv('HF_HUB_OFFLINE','1');monkeypatch.setenv('TRANSFORMERS_OFFLINE','1')
    def missing(_uid):raise KeyError('Synthetic arbitrary runtime UID absent from /etc/passwd')
    monkeypatch.setattr(pwd,'getpwuid',missing)
    assert getpass.getuser()=='tulshe-training'
    import torch
    from transformers import Qwen3_5ForConditionalGeneration
    from torch._inductor.runtime.cache_dir_utils import cache_dir
    assert Qwen3_5ForConditionalGeneration.__name__=='Qwen3_5ForConditionalGeneration'
    assert cache_dir()==str(tmp_path/'torchinductor')and not torch.cuda.is_initialized()


@pytest.mark.skipif(not all(__import__('importlib.util',fromlist=['find_spec']).find_spec(name)is not None
    for name in('torch','transformers')),reason='Pinned CPU tokenizer regression runs in worker image; host has no tensor libraries')
def test_actual_pinned_tokenizer_chat_template_returns_bounded_2d_tensor_without_model_or_gpu():
    import os
    from pathlib import Path
    import torch
    from transformers import AutoTokenizer
    base=Path(os.getenv('TULSHE_TEST_QWEN_BASE','/raid/arup/.cache/tulshe-models/Qwen3.5-9B/'+qwen.REVISION))
    assert base.is_dir()and not base.is_symlink()
    manifest=json.loads((base/'tulshe-snapshot.json').read_text())
    assert manifest['checkpoint_digest']==qwen.BASE_DIGEST and manifest['upstream_revision']==qwen.REVISION
    tokenizer=AutoTokenizer.from_pretrained(str(base),local_files_only=True,trust_remote_code=False)
    ids=qwen._chat_tokens(tokenizer,'Name the original project marker.')
    assert torch.is_tensor(ids)and ids.ndim==2 and ids.shape[0]==1 and 1<=ids.shape[1]<=128
    assert ids.device.type=='cpu'and ids.dtype==torch.long and not torch.cuda.is_initialized()


@pytest.mark.skipif(__import__('importlib.util',fromlist=['find_spec']).find_spec('torch')is None,
    reason='Actual tensor shape checks run in pinned CPU worker image')
def test_chat_token_transport_explicitly_rejects_dict_wrong_rank_and_oversized_tensor():
    import torch
    class Tokenizer:
        def __init__(self,value):self.value=value;self.options=None
        def apply_chat_template(self,messages,**kwargs):self.options=kwargs;return self.value
    good=Tokenizer(torch.zeros((1,4),dtype=torch.long));assert qwen._chat_tokens(good,'Bounded').shape==(1,4)
    assert good.options['return_dict']is False and good.options['return_tensors']=='pt'
    for value in({'input_ids':torch.zeros((1,4),dtype=torch.long)},torch.zeros(4,dtype=torch.long),
        torch.zeros((2,4),dtype=torch.long),torch.zeros((1,129),dtype=torch.long),torch.zeros((1,4),dtype=torch.float32)):
        with pytest.raises(NativeError):qwen._chat_tokens(Tokenizer(value),'Bounded')
