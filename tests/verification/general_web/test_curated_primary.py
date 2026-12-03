"""Curated source transport fixtures; these do not grant real source approval."""
from copy import deepcopy
import hashlib
from datetime import datetime, timezone

import pytest

from services.research import curated, web
from services.research.engine import ResearchError, verify_report


@pytest.fixture
def policy():
    return {'schema_version':'2.0.0','id':'fixture-primary','label':'Fixture primary collection','version':'fixture1',
            'search_recipients':[],'terms_version':'fixture-no-real-approval','retention_policy':'Fixture captures only',
            'terms_approved':True,'sources_approved':True,'no_paid_upstreams':True,'expires_at':'2030-01-01T00:00:00Z',
            'sources':[{'host':host,'license':'Fixture CC0','retention_days':days,'max_capture_chars':16000,'path_prefixes':['/articles/']}
                       for host,days in [('alpha.example',2),('beta.example',3)]],
            'discovery':{'kind':curated.KIND,'entries':[
                {'title':'Solar measurements','url':'https://alpha.example/articles/solar','topics':['solar','measurements','radiation']},
                {'title':'Solar observations','url':'https://beta.example/articles/solar','topics':['solar','measurements','radiation']},
                {'title':'Planet counts','url':'https://alpha.example/articles/planets','topics':['planet','solar system']}]}}


class Network:
    def __init__(self, pages=None):
        self.calls=[];self.pages=pages or {}
    def __call__(self,url,**kwargs):
        self.calls.append((url,kwargs))
        if url.endswith('/robots.txt'):
            return 200,{},b'User-agent: *\nAllow: /\n'
        text = (b'Solar measurements from a second instrument indicate 73.2 units per year. Solar observations require another calibrated instrument.'
                if 'beta.example' in url else b'Solar measurements indicate 67.4 units per year. Solar observations require calibrated instruments.')
        return self.pages.get(url,(200,{'content-type':'text/html'},
            b'<header>Account cookie navigation.</header><main><article>'+text+b' Unrelated frogs live near water.</article><figure>Copyright third-party image and caption.</figure></main><footer>Other links.</footer>'))


def test_curated_discovery_no_question_egress_and_exact_retention(policy):
    profile=web.parse_profile(policy);network=Network();reservations=[]
    report=web.run_web_research('What are the solar measurements?',profile=profile,_request=network,
                               limits={'max_searches':1,'max_pages':2},tool_reserve=lambda kind,n:reservations.append((kind,n))or True)
    assert report['qualification']['live_search'] is False
    assert report['qualification']['live_capture'] is True and report['qualification']['synthetic_corpus'] is False
    assert report['qualification']['discovery_method']==curated.KIND and report['coverage']=='partial'
    assert report['budget']['searches_used']==1 and report['budget']['pages_used']==2
    assert reservations.count(('search',1))==1 and reservations.count(('page',1))==2
    assert all('/search?'not in url and 'What'not in url and '?'not in url for url,_ in network.calls)
    assert report['plan']['search_attempts']==[{'page':1,'query':'What are the solar measurements?','method':curated.KIND,'query_transferred':False}]
    assert 'not sent to a search service' in web.data_handling_terms(profile)
    assert web.capabilities('free',30,profile=profile,enabled=True)[0]['id']=='research-primary-brief'
    assert web.capabilities('free',30,profile=profile,enabled=True)[0]['retention_days']==2
    assert len(report['sources'])==2 and all(source['response_sha256'] for source in report['sources'])
    for source in report['sources']:
        assert source['digest']==hashlib.sha256(source['passage'].encode()).hexdigest()
        assert source['retention_days'] in (2,3)
        assert datetime.fromisoformat(source['expires_at'])>datetime.fromisoformat(source['retrieved_at'])
        assert 'third-party'not in source['passage'] and 'cookie'not in source['passage']
    for claim in report['claims']:
        source=next(s for s in report['sources']if s['id']==claim['source_ids'][0])
        assert claim['text'] in source['passage'] and len(claim['text'])<=800
        # Adjacent literal context can remain; relevance is not entailment.
        assert 'solar' in claim['text'].casefold()
    verify_report(report,allowed_hosts=profile.hosts)


def test_curated_no_match_never_fetches_arbitrary_question_url(policy):
    network=Network();report=web.run_web_research('xyzzy https://169.254.169.254/latest/metadata',profile=web.parse_profile(policy),_request=network)
    assert network.calls==[] and report['claims']==report['sources']==[]
    assert report['budget']['searches_used']==1 and report['budget']['pages_used']==0
    assert report['completion_reason']=='no_matching_curated_sources' and report['coverage']=='none'


def test_no_budget_or_durable_reservation_failure_does_not_dispatch(policy):
    for limits,reserve in [({'max_searches':0},None),({},lambda _k,_n:False)]:
        network=Network();report=web.run_web_research('Solar measurements',profile=web.parse_profile(policy),limits=limits,_request=network,tool_reserve=reserve)
        assert network.calls==[] and report['budget']['searches_used']==0


@pytest.mark.parametrize('mutate',[
    lambda p:p.update(search_origin='https://search.example'),
    lambda p:p.update(search_recipients=['An external recipient']),
    lambda p:p['discovery'].update(extra=True),
    lambda p:p['discovery'].update(kind='random-web'),
    lambda p:p['discovery']['entries'][0].update(url='https://alpha.example/private/secret'),
    lambda p:p['discovery']['entries'][0].update(url='https://alpha.example/articles/solar?q=question'),
    lambda p:p['discovery']['entries'][0].update(url='https://alpha.example/articles/solar#evidence'),
    lambda p:p['discovery']['entries'][0].update(url='https://alpha.example/articles/%2e%2e/private'),
    lambda p:p['discovery']['entries'][0].update(topics=[{'not':'a string'}]),
    lambda p:p['discovery']['entries'].append(deepcopy(p['discovery']['entries'][0])),
])
def test_v2_profile_cannot_expand_literal_approved_scope(policy,mutate):
    mutate(policy)
    with pytest.raises(ResearchError):web.parse_profile(policy)


def test_v1_search_contract_stays_explicit(policy):
    policy.update(schema_version='1.0.0',search_origin='https://search.example',search_recipients=['Fixture engine'])
    del policy['discovery'];profile=web.parse_profile(policy)
    assert profile.discovery_kind=='searxng-v1' and profile.entries==() and profile.search_origin=='https://search.example'
    assert web.capabilities('free',7,profile=profile,enabled=True)[0]['id']=='research-web-brief'


def test_curated_redirect_cannot_fetch_unlisted_even_within_licensed_prefix(policy):
    policy['discovery']['entries']=policy['discovery']['entries'][:1]
    network=Network({'https://alpha.example/articles/solar':(302,{'location':'/articles/unreviewed'},b'')})
    report=web.run_web_research('solar measurements',profile=web.parse_profile(policy),_request=network)
    assert len(network.calls)==2 and not any('unreviewed'in url for url,_ in network.calls)
    assert report['budget']['pages_used']==1 and report['claims']==[]


def test_exact_excerpts_preserve_decimal_values_and_bounded_substrings():
    passage=('Unrelated header. Solar measurements put the rate at 67.4 kilometres per year. '
             'Solar measurements from another method put the rate at 73.2 kilometres per year. '
             +'Solar measurements '+('carefully '*130)+'are recorded.')
    rows=curated.excerpts(passage,'Compare solar measurements')
    assert any('67.4'in row for row in rows) and any('73.2'in row for row in rows)
    assert 1<=len(rows)<=3 and all(row in passage and 20<=len(row)<=800 for row in rows)
    assert curated.excerpts(passage,'unmatchedxyzzy')==[]


def test_source_fact_cap_preserves_requested_details_in_exact_context_windows():
 from services.research import curated
 passage=' '.join('Solar evidence detail '+str(i)+' is a distinct original bounded finding.' for i in range(12))
 claims=curated.excerpts(passage,'List the distinct solar evidence details.')
 assert 1<=len(claims)<=curated.MAX_CLAIMS_PER_SOURCE==8
 assert len(set(claims))==len(claims) and all(value in passage and len(value)<=640 for value in claims)
 assert all(any('Solar evidence detail '+str(i)+' is' in value for value in claims)for i in range(12))
