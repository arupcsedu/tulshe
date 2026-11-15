"""Dedicated native prompts use their exact tokenizer rather than fixture bytes."""
from .test_publication_safety import actor
from . import jobs,safety,catalog

def test_dedicated_native_quote_accepts_tokenized_prompt_larger_than_fixture_byte_bound(actor,monkeypatch):
    client,_,workspace=actor
    cap=dict(catalog.capabilities('creator')['capabilities'][0])
    cap.update(id='text-dedicated-cache',route='native-dedicated-text',environment_profile='gpu-dedicated-cache',limits={'max_input_tokens':1792,'max_output_tokens':128},cache_profile_id='synthetic-profile',cache_profile_digest='a'*64,deployment_cell_id='synthetic-cell')
    monkeypatch.setattr(jobs,'capabilities',lambda *_a,**_k:{'capabilities':[cap]})
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','synthetic-policy','synthetic-scanner',True))
    from services.workers import text_preflight
    observed=[]
    def tokenize(prompt,accepted,parameters,*,workspace_id):
        observed.append((prompt,workspace_id,accepted['id']));return 1024
    monkeypatch.setattr(text_preflight,'input_tokens',tokenize)
    project=client.post('/v1/projects',json={'name':'Dedicated tokenizer boundary'}).json()
    prompt='The observatory catalogs public star patterns. '*140
    assert len(prompt.encode())>1792
    response=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-dedicated-cache','input':{'prompt':prompt},'parameters':{'max_output_tokens':8}})
    assert response.status_code==201,response.text
    assert observed==[(prompt,workspace,'text-dedicated-cache')]
    assert response.json()['cache_profile_id']=='synthetic-profile'
