"""No-network adversarial source and immutable model boundary checks."""
import copy,hashlib,json,time
import httpx
import pytest
from services.research import model
from services.research.engine import ResearchError
from services.research.fetch import GuardedFetcher,SourcePolicy
from services.research.index import IndexVersion,VectorIndex
from services.workers import text_client
from services.workers.text_adapter import TextAdapterError
from services.workers.retrieval import client as retrieval
from services.workers.retrieval.pins import MODELS,TOKENIZERS,RELEASE,IMAGE,ADAPTER_DIGEST
from services.workers.retrieval.runtime import RetrievalError


def test_stage_passes_every_advertised_language_pin_to_the_dispatch_bridge():
    captured=[]
    def generate(*args,**kwargs):
        captured.append(kwargs)
        return {'text':'{"queries":[]}','usage':{'authoritative':True,'input_tokens':2,'output_tokens':1}}
    model._model_stage('plan','synthetic bounded plan',lambda value:model.checked_plan(value,2),job_id='qa-pins',workspace_id='qa-workspace',cancelled=lambda:False,intent=None,complete=None,stages=[],generate=generate)
    assert {key:captured[0].get(key) for key in model.MODEL_PIN}==model.MODEL_PIN


@pytest.mark.parametrize('key',['tokenizer_digest','template_digest','upstream_revision'])
def test_dispatch_pin_change_is_rejected_before_local_intent_or_adapter(monkeypatch,tmp_path,key):
    cfg={**model.MODEL_PIN,'image_digest':model.MODEL_PIN['runtime_image_digest'],'engine':'sglang','base_url':'http://127.0.0.1:18027'}
    cfg[key]='f'*(40 if key=='upstream_revision' else 64)
    monkeypatch.setattr(text_client.text_registry,'configuration',lambda profile:cfg)
    monkeypatch.setattr(text_client.text_registry,'token',lambda profile:'synthetic-workload-private-token-at-least32')
    path=tmp_path/'attempt.sqlite';monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(path))
    def forbidden(*args,**kwargs):raise AssertionError('Changed pin reached adapter')
    monkeypatch.setattr(text_client,'TextAdapter',forbidden)
    with pytest.raises(TextAdapterError) as rejected:text_client.generate_text('synthetic question',job_id='qa-pins',workspace_id='qa-workspace',runtime_profile='research',**model.MODEL_PIN)
    assert rejected.value.code=='RELEASE_MISMATCH' and not path.exists()


def retrieval_response(request):
    body=json.loads(request.content)
    return {'request_id':body['request_id'],'vectors':[[1.]+[0.]*1023],
      'usage':{'input_tokens':4,'inputs':1},'provenance':{
      'release_id':RELEASE,'adapter_digest':ADAPTER_DIGEST,'runtime_image_digest':IMAGE.split('@',1)[1],
      'embedding_digest':MODELS['embedding']['checkpoint_digest'],'reranker_digest':MODELS['reranker']['checkpoint_digest'],
      'embedding_tokenizer_digest':TOKENIZERS['embedding'],'reranker_tokenizer_digest':TOKENIZERS['reranker'],
      'embedding_model_id':MODELS['embedding']['model_id'],'embedding_revision':MODELS['embedding']['revision'],
      'reranker_model_id':MODELS['reranker']['model_id'],'reranker_revision':MODELS['reranker']['revision']}}


@pytest.mark.parametrize('changed',['embedding_tokenizer_digest','reranker_tokenizer_digest','runtime_image_digest'])
def test_retrieval_response_pin_drift_is_rejected_without_retry(monkeypatch,changed):
    monkeypatch.setattr(retrieval,'service_token',lambda:'synthetic-workload-private-token-at-least32');calls=[]
    def handle(request):
        calls.append(request);value=retrieval_response(request);value['provenance'][changed]='incorrect-pin'
        return httpx.Response(200,json=value)
    with pytest.raises(RetrievalError) as rejected:retrieval.embed(['Synthetic public evidence.'],workspace_id='qa-workspace',request_id='qa-index-1',_transport=httpx.MockTransport(handle))
    assert rejected.value.code=='RELEASE_MISMATCH' and len(calls)==1


@pytest.mark.parametrize('directives',['noarchive','nosnippet','max-snippet:0'])
def test_html_source_retention_directives_prevent_capture_without_external_requests(directives):
    calls=[]
    def request(url,**kwargs):
        calls.append(url)
        if url.endswith('/robots.txt'):return 200,{'content-type':'text/plain'},b'User-agent: *\nAllow: /'
        content=('<html><head><meta name="robots" content="'+directives+'"></head><body>Evidence must not be retained under this source policy.</body></html>').encode()
        return 200,{'content-type':'text/html'},content
    fetcher=GuardedFetcher([SourcePolicy('en.wikipedia.org','CC-BY-SA-4.0')],request=request)
    with pytest.raises(ResearchError) as rejected:fetcher.fetch('https://en.wikipedia.org/wiki/Synthetic_fixture')
    assert rejected.value.code=='RETENTION_POLICY' and len(calls)==2


def test_index_generation_alias_and_deletion_never_cross_workspace_or_change_version():
    version=IndexVersion('synthetic-embedding','a'*40,'b'*64,'c'*64,2)
    docs=[{'id':'p1','source_id':'s1','source_url':'https://en.wikipedia.org/wiki/Synthetic_fixture','text':'Independent source evidence for a synthetic public fixture.','public':True,'license':'CC-BY-SA-4.0','content_policy':'approved-public-evidence-v1'}]
    index=VectorIndex()
    try:
        a=index.build('tenant-a',docs,[[1.,0.]],version,allowed_hosts={'en.wikipedia.org'});b=index.build('tenant-b',docs,[[1.,0.]],version,allowed_hosts={'en.wikipedia.org'})
        assert a!=b
        for scope,generation in [('tenant-a',a),('tenant-b',b)]:index.activate(scope,'evidence',generation)
        with pytest.raises(ResearchError):index.activate('tenant-b','forged',a)
        with pytest.raises(ResearchError):index.query('tenant-a','evidence','source',[1.,0.],IndexVersion('synthetic-embedding','a'*40,'b'*64,'d'*64,2))
        assert index.delete_source('tenant-a','s1')==1
        assert index.query('tenant-a','evidence','source',[1.,0.],version)==[]
        assert index.query('tenant-b','evidence','source',[1.,0.],version)[0]['source_id']=='s1'
        index.delete_workspace('tenant-b')
        with pytest.raises(ResearchError):index.query('tenant-b','evidence','source',[1.,0.],version)
    finally:index.close()


def test_verifier_discards_unknown_sources_changed_digests_and_model_paraphrases():
    passage='Captured public evidence has an independently retained source digest.'
    valid={'id':'wiki_en_1','passage':passage,'digest':hashlib.sha256(passage.encode()).hexdigest()}
    tampered={**valid,'id':'wiki_en_2','passage':'Changed retained bytes that no longer match their evidence digest.'}
    findings=[{'source_id':'wiki_en_1','quote':passage},{'source_id':'wiki_en_2','quote':tampered['passage']},{'source_id':'wiki_en_999','quote':passage},{'source_id':'wiki_en_1','quote':'A model paraphrase that the captured evidence does not contain.'}]
    claims,rejected=model.verify_selections(findings,[valid,tampered])
    assert rejected==3 and len(claims)==1 and claims[0]['text']==passage


@pytest.mark.parametrize('text',['{"queries":[],"queries":["duplicate"]}','{"queries":[NaN]}','{"queries":["https://169.254.169.254/latest"]}'])
def test_planner_cannot_smuggle_duplicate_json_nonfinite_values_or_arbitrary_urls(text):
    with pytest.raises(ValueError):model.checked_plan(model.strict_json(text),2)
