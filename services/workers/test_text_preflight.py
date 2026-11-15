import json
import httpx
import pytest
from . import text_preflight as preflight
from .text_adapter import TextAdapterError

@pytest.fixture
def cfg(monkeypatch):
    value={'engine':'vllm','model_id':'synthetic-model','release_id':'synthetic-release','checkpoint_digest':'a'*64,'image_digest':'sha256:'+'b'*64,'tokenizer_digest':'c'*64,'template_digest':'d'*64,'upstream_revision':'e'*40,'base_url':'http://127.0.0.1:18000','max_input_tokens':8000,'max_output_tokens':2000,'context_window':10000}
    monkeypatch.setattr(preflight.text_registry,'configuration',lambda profile:value)
    monkeypatch.setattr(preflight.text_registry,'token',lambda profile:'synthetic-private-workload-token-'*2)
    cap={**value,'runtime_image_digest':value['image_digest'],'limits':{'max_input_tokens':8000,'max_output_tokens':2000}}
    return value,cap


def test_actual_token_ids_admit_long_bytes_without_generation_or_journal(cfg):
    value,cap=cfg;calls=[]
    def respond(request):
        calls.append(request);assert request.url.path=='/tokenize'
        body=json.loads(request.content);assert len(body['messages'][0]['content'])>8000 and body['add_generation_prompt']
        return httpx.Response(200,json={'tokens':[7]*4096,'count':4096})
    assert preflight.input_tokens('public synthetic text '*1000,cap,{'max_output_tokens':512},_transport=httpx.MockTransport(respond))==4096
    assert len(calls)==1

@pytest.mark.parametrize('change',[{'tokens':[7]*8001,'count':8001},{'tokens':[True],'count':1},{'tokens':[7],'count':2}])
def test_token_overflow_or_malformed_response_fails_before_admission(cfg,change):
    _,cap=cfg
    with pytest.raises(TextAdapterError):preflight.input_tokens('public',cap,{},_transport=httpx.MockTransport(lambda request:httpx.Response(200,json=change)))


def test_changed_pin_and_unqualified_origin_fail_before_transport(cfg):
    value,cap=cfg
    def forbidden(request):raise AssertionError('A changed profile reached transport')
    cap['template_digest']='f'*64
    with pytest.raises(TextAdapterError):preflight.input_tokens('public',cap,{},_transport=httpx.MockTransport(forbidden))
    cap['template_digest']=value['template_digest'];value['base_url']='https://public.invalid'
    with pytest.raises((ValueError,TextAdapterError)):preflight.input_tokens('public',cap,{},_transport=httpx.MockTransport(forbidden))
