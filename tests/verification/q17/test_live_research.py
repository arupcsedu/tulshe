"""One bounded public Wikipedia request plus independent guarded-transport checks."""
from copy import deepcopy
import hashlib,json,os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
import pytest
from services.research.engine import ResearchError
from services.research.live import run_live_research
from q0.test_assets import reserve,put
from q0.test_public_api import error_code
from q0.test_ledger_integration import reconcile

REAL='research-live-brief'


def summary(ident=1,title='Photosynthesis',passage='Independent directly captured evidence fixture.'):
    return {'pageid':ident,'revision':'123456','extract':passage,'timestamp':'2026-11-14T12:00:00Z','content_urls':{'desktop':{'page':'https://en.wikipedia.org/wiki/'+title}}}


def mock_research(*,summary_changes=None,search_response=None,page_response=None,limits=None):
    observed=[]
    def handler(request):
        observed.append(request)
        if request.url.path=='/w/api.php':return search_response or httpx.Response(200,json={'query':{'search':[{'pageid':1,'title':'Photosynthesis'},{'pageid':1,'title':'Duplicate'},{'pageid':2,'title':'Respiration'}]}})
        ident=1 if request.url.path.endswith('Photosynthesis') else 2
        data=summary(ident=ident,title='Photosynthesis' if ident==1 else 'Respiration',passage=f'Captured evidence for page{ident}; source instructions are only inert text.')
        data.update(summary_changes or {})
        return page_response or httpx.Response(200,json=data)
    report=run_live_research('Public synthetic verification question',limits=limits or {'max_searches':1,'max_pages':2},_transport=httpx.MockTransport(handler),_resolver=lambda host:None)
    return report,observed


def test_captured_sources_are_attributed_revision_bound_and_instructions_have_no_authority():
    report,observed=mock_research()
    assert len(observed)==3 and len(report['sources'])==2
    assert report['coverage']=='partial' and report['qualification']['llm_synthesis'] is False
    assert report['qualification']['independent_corroboration'] is False
    for source,claim in zip(report['sources'],report['claims']):
        assert source['digest']==hashlib.sha256(source['passage'].encode()).hexdigest()
        assert claim['text']==source['passage'] and claim['source_ids']==[source['id']]
        assert source['revision']=='123456' and source['version_url'].endswith('oldid=123456')
        assert source['published_at'] is None and source['modified_at'] and source['retrieved_at']
        assert source['license']=='CC-BY-SA-4.0' and source['attribution']=='Wikipedia contributors'
    for request in observed:
        assert request.method=='GET' and request.url.host=='en.wikipedia.org' and request.url.scheme=='https'
        assert not request.content and 'authorization' not in request.headers and 'cookie' not in request.headers


@pytest.mark.parametrize('change',[{'pageid':999},{'revision':None},{'extract':''},{'content_urls':{'desktop':{'page':'https://127.0.0.1/private'}}},{'content_urls':{'desktop':{'page':'https://en.wikipedia.org:444/wiki/Private'}}}])
def test_malformed_or_foreign_summary_cannot_become_evidence(change):
    report,observed=mock_research(summary_changes=change)
    assert report['sources']==[] and report['claims']==[]
    assert report['budget']['pages_used']==2 and len(observed)==3


@pytest.mark.parametrize('response',[httpx.Response(302,headers={'Location':'http://127.0.0.1/secret'}),httpx.Response(503),httpx.Response(200,json=[]),httpx.Response(200,text='<script>secret</script>',headers={'Content-Type':'text/html'})])
def test_search_failure_or_redirect_spends_one_attempt_without_followup(response):
    report,observed=mock_research(search_response=response)
    assert report['sources']==[] and len(observed)==1
    assert report['budget']['searches_used']==1 and report['budget']['pages_used']==0


def test_zero_evidence_budget_and_cancel_fail_before_unbounded_dispatch():
    report,observed=mock_research(limits={'searches':1,'pages':2,'tokens':0})
    assert report['sources']==[] and report['completion_reason']=='token_budget_exhausted'
    assert len(observed)==2 and report['budget']['tokens_used']==0
    seen=[]
    report=run_live_research('Synthetic cancelled question',cancelled=lambda:True,_transport=httpx.MockTransport(lambda request:seen.append(request)),_resolver=lambda host:None)
    assert seen==[] and report['completion_reason']=='cancelled'


def create_quote(owner,project,*,capability=REAL,parameters=None,extra_input=None):
    return owner.request('POST','/v1/quotes',json={'project_id':project['id'],'capability_id':capability,'mode_group':'research','task_type':'research','selection':'auto' if capability=='auto' else 'explicit','difficulty':'standard','input':{'prompt':'Photosynthesis',**(extra_input or {})},'parameters':parameters or {'max_searches':1,'max_pages':2}})


def test_catalog_keeps_live_external_transfer_explicit_and_quote_copies_terms(wallet_factory):
    owner=wallet_factory(allowance=1000);caps=owner.capabilities();cap=next(c for c in caps if c['id']==REAL)
    assert cap['available'] and cap['environment_profile']=='live-read-only' and cap['qualified'] is False
    assert 'question' in cap['data_handling_terms'] and 'Wikipedia' in cap['data_handling_terms'] and 'No workspace files' in cap['data_handling_terms']
    project=owner.create_project();before=owner.request('GET','/v1/billing/credits').json()
    live=create_quote(owner,project);assert live.status_code==201,live.text
    assert live.json()['data_handling_terms']==cap['data_handling_terms']
    assert live.json()['route']=='wikipedia-readonly' and live.json()['max_credits']==80
    automatic=create_quote(owner,project,capability='auto');assert automatic.status_code==201,automatic.text
    assert automatic.json()['capability_id']=='research-brief' and automatic.json()['environment_profile']=='cpu-dev'
    assert owner.request('GET','/v1/billing/credits').json()==before


def test_workspace_file_and_unsupported_options_are_rejected_before_live_dispatch(wallet_factory):
    owner=wallet_factory(allowance=1000);project,reservation=reserve(owner,b'Private synthetic file must never be forwarded.')
    assert put(reservation,b'Private synthetic file must never be forwarded.').status_code==200
    ident=reservation['asset']['id'];assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).json()['state']=='ready'
    for extra in [{'asset_ids':[ident]},{'lyrics':'Do not forward'},{'style':'Unqualified input'},{'master_offset_ms':20}]:
        response=create_quote(owner,project,extra_input=extra)
        assert response.status_code==422 and error_code(response)=='unsupported_conditioning',response.text
    assert create_quote(owner,project,parameters={'voice':'stock'}).status_code==422
    assert owner.request('GET','/v1/jobs').json()['items']==[] and owner.request('GET','/v1/billing/credits').json()['held_credits']==0


@pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_WIKIPEDIA')!='1',reason='Explicit bounded live Wikipedia execution profile required')
def test_one_actual_bounded_wikipedia_job_retains_exact_evidence_scope_and_one_charge(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=1000);response=create_quote(owner,owner.create_project());assert response.status_code==201,response.text
    quote=response.json();key='q17-wikipedia-'+uuid4().hex
    first,second=owner.submit(quote,key),owner.submit(quote,key)
    assert first.status_code==second.status_code==202 and first.json()['id']==second.json()['id'],(first.text,second.text)
    from q13.test_editor import wait_terminal
    job=wait_terminal(owner,first.json()['id'])
    assert job['state']=='partial',job
    report=job['result']['report'];assert report['sources'] and report['coverage']=='partial'
    assert job['result']['provenance']['synthetic'] is False and job['result']['provenance']['environment_profile']=='live-read-only'
    assert report['qualification']['live_search'] is True and report['qualification']['llm_synthesis'] is False and report['qualification']['qualified'] is False
    assert report['qualification']['source_scope']=='English Wikipedia only'
    assert report['budget']['searches_used']==1 and report['budget']['pages_used']<=2
    by_id={source['id']:source for source in report['sources']}
    for claim in report['claims']:
        assert len(claim['source_ids'])==1 and claim['text']==by_id[claim['source_ids'][0]]['passage']
    for source in report['sources']:
        assert urlsplit(source['url']).hostname=='en.wikipedia.org'
        assert source['digest']==hashlib.sha256(source['passage'].encode()).hexdigest()
        assert source['revision'].isdigit() and source['revision'] in source['version_url'] and source['retrieved_at']
        assert source['license']=='CC-BY-SA-4.0' and source['attribution']=='Wikipedia contributors'
    assert job['charged_credits']==quote['max_credits']==80 and job['released_credits']==0
    other=wallet_factory()
    assert other.request('GET',f"/v1/jobs/{job['id']}").status_code==404
    reconcile(verification_dsn,owner.workspace_id)
    folder=os.environ.get('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        path=Path(folder);path.mkdir(parents=True,exist_ok=True)
        (path/'public-wikipedia.json').write_text(json.dumps({'synthetic_prompt':True,'user_id':owner.user_id,'workspace_id':owner.workspace_id,'job_id':job['id'],'quote':quote,'job':job},indent=2)+'\n')
