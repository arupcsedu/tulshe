"""Bounded Wikipedia-only research with directly captured, attributed evidence.

This is read-only retrieval, not arbitrary web research or model entailment.
Only fixed MediaWiki search and PCS summary endpoints can be contacted. No
workspace assets, credentials, cookies, or client-provided URLs are forwarded.
"""
from __future__ import annotations
import hashlib
import ipaddress
import json
import socket
import time
from datetime import datetime, timezone
from urllib.parse import quote,urlencode
from typing import Callable
import httpx
from .engine import ResearchBudget, ResearchError, _integer_limit, canonical_url, verify_report

HOST = 'en.wikipedia.org'
ORIGIN = 'https://' + HOST
MAX_RESPONSE_BYTES = 512 * 1024
MAX_PASSAGE_CHARS = 24000
USER_AGENT = 'TulsheResearch/1.0 (+https://github.com/arupcsedu/tulshe)'
SCOPE_NOTE = ('This report captures English Wikipedia summaries only. It does not cover the entire web, '
              'independently corroborate claims, or establish that a question is fully answered. '
              'Wikipedia contributors retain attribution under CC BY-SA; inspect linked revisions before reuse.')


def _public_dns(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise ResearchError('URL_POLICY', 'Research DNS must resolve only to public addresses')


def _json_get(client, path, params, *, deadline, cancelled, resolver, pinned=False):
    if cancelled(): raise ResearchError('CANCELLED', 'Research was cancelled')
    if time.monotonic() >= deadline: raise ResearchError('DEADLINE', 'Research deadline expired')
    if pinned:
        from .fetch import pinned_get
        code,headers,captured=pinned_get(ORIGIN+path+('?' + urlencode(params) if params else ''),deadline=deadline,cancelled=cancelled,maximum=MAX_RESPONSE_BYTES,accept='application/json')
        if code!=200:raise ResearchError('SOURCE_UNAVAILABLE','The approved source did not return usable evidence')
        if 'application/json' not in headers.get('content-type','').lower():raise ResearchError('MALFORMED_SOURCE','Expected a JSON evidence response')
        try:data=json.loads(captured)
        except (ValueError,UnicodeDecodeError):raise ResearchError('MALFORMED_SOURCE','Evidence was not a JSON object') from None
        if not isinstance(data,dict):raise ResearchError('MALFORMED_SOURCE','Evidence was not a JSON object')
        return data
    resolver(HOST)
    # Fixed origin and path; redirects never gain authority to select a URL.
    with client.stream('GET', ORIGIN + path, params=params, headers={'User-Agent': USER_AGENT, 'Accept':'application/json'}) as response:
        if response.status_code != 200:
            raise ResearchError('SOURCE_UNAVAILABLE', 'The approved source did not return usable evidence')
        if 'application/json' not in response.headers.get('content-type', '').lower():
            raise ResearchError('MALFORMED_SOURCE', 'Expected a JSON evidence response')
        captured = bytearray()
        for chunk in response.iter_bytes():
            if cancelled(): raise ResearchError('CANCELLED', 'Research was cancelled')
            if time.monotonic() >= deadline: raise ResearchError('DEADLINE', 'Research deadline expired')
            captured.extend(chunk)
            if len(captured) > MAX_RESPONSE_BYTES:
                raise ResearchError('SOURCE_TOO_LARGE', 'Evidence response exceeds its bounded byte limit')
    try: data=json.loads(captured)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ResearchError('MALFORMED_SOURCE', 'Evidence was not a JSON object') from exc
    if not isinstance(data,dict): raise ResearchError('MALFORMED_SOURCE', 'Evidence was not a JSON object')
    return data


def run_live_research(prompt: str, mode: str = 'research_brief', limits: dict | None = None, *,
                      cancelled: Callable[[],bool] = lambda: False,
                      now: Callable[[],datetime] = lambda: datetime.now(timezone.utc),
                      _transport=None, _resolver=_public_dns, _budget=None,
                      _deadline=None, _single_search=False, _search_intent=None) -> dict:
    """Retrieve captured summaries; transport/resolver injection is for CPU tests.

    Every search/page attempt consumes quota before network dispatch, including
    failures. Token budget is a conservative whitespace evidence-unit budget;
    no language model tokens or paid search charges are claimed by this profile.
    """
    if mode not in {'research_brief','deep_research'}:
        raise ResearchError('UNSUPPORTED_MODE','Choose a bounded research capability')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>32000:
        raise ResearchError('INVALID_INPUT','A bounded research question is required')
    limits=limits or {};deep=mode=='deep_research'
    budget=_budget or ResearchBudget(_integer_limit(limits,('searches','max_searches'),60 if deep else 12),
                          _integer_limit(limits,('pages','max_pages'),20 if deep else 10),
                          _integer_limit(limits,('tokens','max_tokens'),32000 if deep else 12000))
    query=prompt.strip()[:512]
    deadline=_deadline or time.monotonic()+(120 if deep else 60)
    sources=[];claims=[];seen=set();seen_results=set();unresolved=[SCOPE_NOTE]
    reason='scope_limited_wikipedia';offset=0
    plan={'question':prompt,'mode':mode,'branches':['search English Wikipedia','capture immutable revision references','verify exact captured passages'],
          'read_only':True,'corpus_version':'wikipedia-summary-v1','synthesis':'extractive-live',
          'search_query':query,'source_scope':'English Wikipedia only','query_disclosure':'The question (up to 512 characters) is sent to Wikipedia. No workspace files are sent.'}
    if len(prompt.strip())>512:unresolved.append('The search query was bounded to the first 512 characters of the question.')
    def stop(code):
        return {'CANCELLED':'cancelled','DEADLINE':'deadline_exhausted'}.get(code)
    with httpx.Client(transport=_transport,timeout=httpx.Timeout(5,connect=3),follow_redirects=False,trust_env=False) as client:
        while True:
            if cancelled():reason='cancelled';break
            if time.monotonic()>=deadline:reason='deadline_exhausted';break
            if budget.pages_used>=budget.page_limit:reason='page_budget_exhausted';break
            if not budget.reserve('search'):reason='search_budget_exhausted';break
            if _search_intent:_search_intent(query)
            try:
                search=_json_get(client,'/w/api.php',{'action':'query','list':'search','srsearch':query,'srlimit':min(5,budget.page_limit-budget.pages_used),'sroffset':offset,'format':'json','formatversion':2},deadline=deadline,cancelled=cancelled,resolver=_resolver,pinned=_transport is None)
                query_result=search.get('query');rows=query_result.get('search',[]) if isinstance(query_result,dict) else None
                if not isinstance(rows,list):raise ResearchError('MALFORMED_SOURCE','Malformed search results')
            except (ResearchError,httpx.HTTPError,OSError) as exc:
                code=exc.code if isinstance(exc,ResearchError) else 'SOURCE_UNAVAILABLE'
                reason=stop(code) or 'search_unavailable';unresolved.append('Wikipedia search did not complete: '+code);break
            for row in rows:
                if cancelled():reason='cancelled';break
                if not isinstance(row,dict):continue
                ident,title=row.get('pageid'),row.get('title')
                if isinstance(ident,bool) or not isinstance(ident,int) or ident<=0 or not isinstance(title,str) or not 1<=len(title)<=512:continue
                if ident in seen_results:continue
                seen_results.add(ident)
                if not budget.reserve('page'):reason='page_budget_exhausted';break
                try:
                    data=_json_get(client,'/api/rest_v1/page/summary/'+quote(title,safe=''),None,deadline=deadline,cancelled=cancelled,resolver=_resolver,pinned=_transport is None)
                    passage=data.get('extract');revision=data.get('revision')
                    if data.get('pageid')!=ident or not isinstance(passage,str) or not passage.strip() or len(passage)>MAX_PASSAGE_CHARS:
                        raise ResearchError('MALFORMED_SOURCE','Summary identity or passage is invalid')
                    if isinstance(revision,bool) or not str(revision).isdigit():raise ResearchError('MALFORMED_SOURCE','Summary revision is missing')
                    content_urls=data.get('content_urls');desktop=content_urls.get('desktop') if isinstance(content_urls,dict) else None
                    url=canonical_url(desktop.get('page','') if isinstance(desktop,dict) else '',{HOST})
                    if not url.startswith(ORIGIN+'/wiki/'):raise ResearchError('URL_POLICY','Summary URL is not an article')
                    digest=hashlib.sha256(passage.encode()).hexdigest()
                    if url in seen or digest in seen:continue
                    if not budget.reserve('token',len(passage.split())):reason='token_budget_exhausted';break
                    seen.update([url,digest]);source_id='wiki_en_'+str(ident)
                    source={'id':source_id,'title':title,'url':url,'canonical_url':url,'published_at':None,
                            'retrieved_at':now().astimezone(timezone.utc).isoformat().replace('+00:00','Z'),
                            'modified_at':data.get('timestamp'),'revision':str(revision),'version_url':ORIGIN+'/w/index.php?oldid='+str(revision),
                            'passage':passage,'digest':digest,'conflict':False,'license':'CC-BY-SA-4.0','attribution':'Wikipedia contributors'}
                    sources.append(source)
                    claims.append({'id':'claim_'+str(len(claims)+1),'text':passage,'source_ids':[source_id],'supported':True,'conflict':False})
                except (ResearchError,httpx.HTTPError,OSError) as exc:
                    code=exc.code if isinstance(exc,ResearchError) else 'SOURCE_UNAVAILABLE'
                    if stop(code):reason=stop(code);break
                    unresolved.append('Wikipedia summary unavailable for '+title+': '+code)
            if reason in {'cancelled','deadline_exhausted','token_budget_exhausted','page_budget_exhausted'}:break
            if _single_search:break
            continuation_data=search.get('continue');continuation=continuation_data.get('sroffset') if isinstance(continuation_data,dict) else None
            if not rows or isinstance(continuation,bool) or not isinstance(continuation,int) or continuation<=offset:break
            offset=continuation
    if not sources and reason=='scope_limited_wikipedia':reason='no_sources'
    if reason not in {'scope_limited_wikipedia','no_sources'}:unresolved.append('Research stopped before all candidate summaries were checked: '+reason)
    report={'title':prompt.strip()[:160],'summary':'\n\n'.join(c['text'] for c in claims) or 'No verified findings were captured from the approved Wikipedia profile.',
            'claims':claims,'sources':sources,'coverage':'partial' if sources else 'none','completion_reason':reason,
            'unresolved_questions':unresolved,'budget':budget.snapshot(),'plan':plan,
            'qualification':{'profile':'live-read-only','synthetic_corpus':False,'live_search':True,'llm_synthesis':False,'independent_corroboration':False,'source_scope':'English Wikipedia only','paid_upstream_calls':False,'qualified':False}}
    from .report import attach_sections
    attach_sections(report)
    verify_report(report,allowed_hosts={HOST})
    return report
