"""Independent synthetic source mutation controls, no live source or database."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import pytest
from services.api import research_web
from services.research import web
from services.research.engine import ResearchError


@pytest.fixture
def publication(monkeypatch):
 profile=web.parse_profile({'schema_version':'2.0.0','id':'source-bound-control','label':'Original synthetic collection','version':'fixture','search_recipients':[],'terms_version':'synthetic-only','retention_policy':'Original fixture, no real approval','terms_approved':True,'sources_approved':True,'no_paid_upstreams':True,'expires_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),'sources':[{'host':'source.example.test','license':'Original CC0 fixture','retention_days':1,'max_capture_chars':1024,'path_prefixes':['/docs/']}],'discovery':{'kind':'curated-primary-v1','entries':[{'title':'Original solar evidence','url':'https://source.example.test/docs/reviewed','topics':['solar']} ]}})
 def request(url,**kwargs):
  if url.endswith('/robots.txt'):return 404,{'content-type':'text/plain'},b''
  return 200,{'content-type':'text/plain'},b'Original solar evidence states a bounded synthetic fact.'
 report=web.run_web_research('Describe the original solar evidence.',profile=profile,_request=request,limits={'max_searches':1,'max_pages':1})
 quote={'route':'approved-web-readonly','research_web_pins':web.component_pins(profile),'limits':{'max_searches':1,'max_pages':1,'max_evidence_units':12000,'max_report_bytes':120000},'parameters':{}}
 monkeypatch.setattr(research_web,'load_profile',lambda **_kw:profile)
 return quote,report


def test_current_literal_source_and_discovery_scope_publish(publication):
 quote,report=publication;research_web.validate_publication(quote,{'report':report})


@pytest.mark.parametrize('mutation',['unlisted-source','unlisted-redirect','wrong-search-scope','false-live-capture','extended-retention','full-coverage','human-audit','independent-corroboration','qualified','invented-model'])
def test_curated_publication_refuses_scope_or_retention_expansion(publication,mutation):
 quote,report=publication;report=deepcopy(report)
 if mutation=='unlisted-source':report['sources'][0]['url']=report['sources'][0]['canonical_url']='https://source.example.test/docs/unreviewed'
 elif mutation=='unlisted-redirect':report['sources'][0]['redirect_chain']=['https://source.example.test/docs/unreviewed']
 elif mutation=='wrong-search-scope':report['qualification']['live_search']=True
 elif mutation=='false-live-capture':report['qualification']['live_capture']=False
 elif mutation=='extended-retention':report['sources'][0]['expires_at']=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
 elif mutation=='full-coverage':report['coverage']='complete'
 elif mutation=='human-audit':report['qualification']['human_audited']=True
 elif mutation=='independent-corroboration':report['qualification']['independent_corroboration']=True
 elif mutation=='qualified':report['qualification']['qualified']=True
 else:report['qualification']['llm_synthesis']=True
 with pytest.raises(ResearchError)as denied:research_web.validate_publication(quote,{'report':report})
 assert denied.value.code=='REPORT_POLICY'
