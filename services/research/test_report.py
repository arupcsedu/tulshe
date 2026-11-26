"""Reference layout and source-backed producer checks; no live services/models."""
from copy import deepcopy
import json

import pytest

from .engine import ResearchError,run_research,verify_report
from .live import run_live_research
from .model import (run_model_research,checked_selection,verify_selections,
                    _selection_categories,component_pins,PIPELINE_RELEASE)
from .report import (VERSION,TITLES,THEMATIC_KINDS,attach_sections,verify_sections,
                     FROZEN_RELEASE,LIVE_RELEASE,MODEL_RELEASE,WEB_RELEASE,REPORT_RELEASES,
                     DOCUMENT_RELEASE,DOCUMENT_ROUTE)
from . import test_model as model_test,test_live as live_test
from .web import parse_profile,run_web_research,RELEASE as WEB_PIPELINE_RELEASE


def plain_report(count=4):
    report=run_research('solar');report.pop('sections');report.pop('layout_version')
    first=report['claims'][0]
    report['claims']=[{**first,'id':'claim_'+str(i+1)} for i in range(count)]
    return report


def test_all_organized_pipeline_release_identities_share_one_authority():
    from .registry import capabilities,model_capabilities
    from .web_reasoning import ROUTE as reasoned_web, RELEASE as reasoned_web_release
    from .frozen_reasoning import ROUTE as original_corpus, RELEASE as original_corpus_release
    assert REPORT_RELEASES=={'fixture-sglang':FROZEN_RELEASE,'wikipedia-readonly':LIVE_RELEASE,
                            'wikipedia-qwen38-research':MODEL_RELEASE,'approved-web-readonly':WEB_RELEASE,
                            DOCUMENT_ROUTE:DOCUMENT_RELEASE,reasoned_web:reasoned_web_release,
                            original_corpus:original_corpus_release}
    assert FROZEN_RELEASE=='fixture-research-v2'
    assert PIPELINE_RELEASE==component_pins()['pipeline_release_id']==MODEL_RELEASE
    assert WEB_PIPELINE_RELEASE==WEB_RELEASE=='approved-web-extractive-v2'
    assert all(cap['release_id']==LIVE_RELEASE for cap in capabilities('creator',30,enabled=True))
    assert all(cap['release_id']==MODEL_RELEASE for cap in model_capabilities('creator',30,enabled=False))


def test_layout_is_only_a_view_with_canonical_order_and_unchanged_evidence():
    report=plain_report();original=deepcopy(report)
    result=attach_sections(report,{'claim_1':'risks','claim_2':'background','claim_3':'risks'})
    assert result is report and report['layout_version']==VERSION
    assert [s['kind'] for s in report['sections']]==['executive_summary','background','findings','risks','limitations']
    assert report['sections'][0]['claim_ids']==['claim_1','claim_2','claim_3']
    assert report['sections'][3]['claim_ids']==['claim_1','claim_3']
    assert {k:v for k,v in report.items() if k not in ('layout_version','sections')}==original
    verify_report(report)


def test_empty_report_has_only_exact_limitations_and_never_invents_findings():
    report=run_research('unfindable neutronium quasar')
    assert report['claims']==[] and report['coverage']=='none'
    assert report['sections']==[{'id':'section_limitations','kind':'limitations','title':TITLES['limitations'],
                                'claim_ids':[],'relation_ids':[],'notes':report['unresolved_questions']}]
    verify_report(report)


@pytest.mark.parametrize('mutation',[
    lambda r:r.pop('layout_version'),lambda r:r.pop('sections'),
    lambda r:r.update(layout_version='unknown'),lambda r:r['sections'].append(deepcopy(r['sections'][0])),
    lambda r:r['sections'][0].update(kind='unknown'),lambda r:r['sections'][0].update(id='other'),
    lambda r:r['sections'][0].update(title='An unsupported factual heading'),
    lambda r:r['sections'][0].update(extra=True),
    lambda r:r['sections'][0]['claim_ids'].append('invented'),
    lambda r:r['sections'][0].update(claim_ids=['claim_2','claim_1','claim_3']),
    lambda r:r['sections'][1].update(claim_ids=['claim_2','claim_1','claim_3','claim_4']),
    lambda r:r['sections'][1]['claim_ids'].append('claim_1'),
    lambda r:r['sections'][1].update(claim_ids=['claim_1']),
    lambda r:r['sections'][1]['relation_ids'].append('invented'),
    lambda r:r['sections'][-1]['notes'].append('A new unverified limitation'),
    lambda r:r['sections'][0]['notes'].append('New model prose'),
    lambda r:r['sections'].reverse(),lambda r:r['sections'].pop(),
])
def test_layout_tampering_fails_closed(mutation):
    report=attach_sections(plain_report());mutation(report)
    with pytest.raises(ResearchError) as rejected:verify_sections(report)
    assert rejected.value.code=='REPORT_LAYOUT_INVALID'


def test_legacy_joint_absence_is_accepted_without_rewriting():
    report=plain_report();before=deepcopy(report);verify_sections(report);verify_report(report)
    assert report==before


@pytest.mark.parametrize('change',[
    lambda r:r['claims'][0].update(supported=False),
    lambda r:r['claims'][0].update(source_ids=[]),
    lambda r:r['claims'][0].update(id='x'*161),
    lambda r:r['claims'][0].update(id='\ud800'),
    lambda r:r['claims'][0].update(text=''),
    lambda r:r['claims'][0].update(text='\ud800'),
    lambda r:r['sources'][0].update(id='\ud800'),
    lambda r:r['claims'][0].update(source_ids=['invented']),
    lambda r:r['claims'][0].update(source_ids=['\ud800']),
    lambda r:r['claims'][1].update(id=r['claims'][0]['id']),
    lambda r:r.update(unresolved_questions=['x'*2001]),
    lambda r:r.update(unresolved_questions=['x']*65),
    lambda r:r.update(unresolved_questions=['\ud800']),
])
def test_new_layout_bounds_and_supported_claim_policy_are_explicit(change):
    report=plain_report();change(report)
    with pytest.raises(ResearchError):attach_sections(report)


def test_note_and_claim_boundaries_are_inclusive():
    report=plain_report(200);report['unresolved_questions']=['x'*2000]*64
    attach_sections(report);verify_sections(report)
    assert len(report['sections'][1]['claim_ids'])==200
    report=plain_report(201)
    with pytest.raises(ResearchError):attach_sections(report)


def test_unsupported_category_or_unknown_claim_cannot_be_assigned():
    for groups in ({'claim_1':'unknown'},{'invented':'findings'}):
        with pytest.raises(ResearchError):attach_sections(plain_report(),groups)


def test_offline_conflicts_cannot_disappear_from_layout():
    report=run_research('wind electricity')
    discrepancy=next(s for s in report['sections'] if s['kind']=='discrepancies')
    assert discrepancy['claim_ids']==[c['id'] for c in report['claims'] if c['conflict']]
    report['sections'].remove(discrepancy)
    with pytest.raises(ResearchError):verify_report(report)


def test_live_injected_transport_preserves_scope_budget_and_exact_quotations():
    observed,transport=live_test.LiveResearchTests().fixture()
    report=run_live_research('solar power',_transport=transport,_resolver=lambda _host:None)
    assert report['layout_version']==VERSION and report['coverage']=='partial'
    assert len(observed)==3 and report['budget']['pages_used']==2
    assert report['claims'][0]['text']==report['sources'][0]['passage']
    verify_report(report,allowed_hosts={'en.wikipedia.org'})


def test_selection_accepts_legacy_and_only_known_neutral_sections():
    legacy={'source_id':'wiki_en_1','quote':'Solar panels convert sunlight into electricity.'}
    assert checked_selection({'findings':[legacy]},6)['findings']==[{**legacy,'section':'findings'}]
    for kind in THEMATIC_KINDS:
        assert checked_selection({'findings':[{**legacy,'section':kind}]},6)['findings'][0]['section']==kind
    for row in ({**legacy,'section':'a factual headline'},{**legacy,'section':None},{**legacy,'section':'findings','extra':True}):
        with pytest.raises(ValueError):checked_selection({'findings':[row]},6)


def test_first_verified_duplicate_controls_group_and_rejected_rows_do_not():
    base=run_research('solar');source=base['sources'][0];quote=source['passage']
    rows=[{'source_id':'invented','quote':quote,'section':'risks'},
          {'source_id':source['id'],'quote':quote,'section':'methods'},
          {'source_id':source['id'],'quote':quote,'section':'background'}]
    claims,rejected=verify_selections(rows,base['sources'])
    assert len(claims)==1 and rejected==1
    assert _selection_categories(rows,claims)=={claims[0]['id']:'methods'}


def test_model_uses_existing_two_calls_and_restores_layout_without_reinference():
    quote='Solar panels convert sunlight into electricity.'
    fixture,calls,_requests=model_test.ModelResearchTests().fixture({'synthesis':{'findings':[{'source_id':'wiki_en_1','quote':quote,'section':'applications'}]}})
    saved={}
    def intent(stage,request_hash,pins):
        return {'state':'completed',**saved[stage]} if stage in saved else {'state':'new'}
    def complete(stage,request_hash,pins,result,usage):saved[stage]={'result':result,'usage':usage}
    for _ in range(2):
        report=run_model_research('solar',job_id='organized-recovery',workspace_id='fixture',model_intent=intent,model_result=complete,**fixture)
        verify_report(report,allowed_hosts={'en.wikipedia.org'})
    assert len(calls)==2 and len(saved)==2
    assert [s['kind'] for s in report['sections']]==['executive_summary','applications','limitations']
    assert all(s['state']=='checkpoint_recovered' for s in report['model_stages'])
    assert report['coverage']=='partial' and report['qualification']['qualified'] is False
    assert report['component_pins']==component_pins() and PIPELINE_RELEASE.endswith('-v3')


def test_rejected_model_category_falls_back_without_third_call_or_new_prose():
    fixture,calls,_requests=model_test.ModelResearchTests().fixture({'synthesis':{'findings':[{'source_id':'wiki_en_1','quote':model_test.PASSAGE,'section':'unsupported'}]}})
    report=run_model_research('solar',job_id='organized-fallback',workspace_id='fixture',**fixture)
    assert len(calls)==2 and report['model_stages'][-1]['state']=='rejected'
    assert report['qualification']['llm_synthesis'] is False
    assert report['claims'][0]['text']==model_test.PASSAGE
    assert [s['kind'] for s in report['sections']]==['executive_summary','findings','limitations']


def test_approved_web_layout_is_rebuilt_inside_existing_byte_limit():
    profile=parse_profile({'schema_version':'1.0.0','id':'synthetic-policy','label':'Synthetic approved search','version':'fixture-v1',
        'search_origin':'https://search.example','search_recipients':['Synthetic engine'],'terms_version':'synthetic-not-approval-v1',
        'retention_policy':'Synthetic query policy; no actual deployment','terms_approved':True,'sources_approved':True,
        'no_paid_upstreams':True,'expires_at':'2030-01-01T00:00:00Z','sources':[{'host':'alpha.example','license':'Synthetic CC0 fixture',
            'retention_days':2,'max_capture_chars':1024,'path_prefixes':['/articles/']}]})
    requests=[]
    def request(url,**_kwargs):
        requests.append(url)
        if url.startswith('https://search.example'):
            return 200,{'content-type':'application/json'},json.dumps({'results':[{'url':'https://alpha.example/articles/solar','title':'Solar evidence'}]}).encode()
        if url.endswith('/robots.txt'):return 200,{},b'User-agent: *\nAllow: /\n'
        return 200,{'content-type':'text/html'},b'<p>Solar cells turn sunlight into electricity.</p>'
    report=run_web_research('solar',profile=profile,_request=request)
    verify_report(report,allowed_hosts=profile.hosts)
    assert report['layout_version']==VERSION and report['coverage']=='partial'
    assert len(json.dumps(report,ensure_ascii=False).encode())<=report['output_limit_bytes']
    assert report['component_pins']['pipeline_release_id']==WEB_PIPELINE_RELEASE==WEB_RELEASE=='approved-web-extractive-v2'
