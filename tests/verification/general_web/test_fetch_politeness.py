"""Guarded extraction/rate fixtures; no real network operations."""
from unittest.mock import patch
import pytest
from services.research import fetch
from services.research.engine import ResearchError


class Clock:
    def __init__(self):self.now=0.
    def monotonic(self):return self.now
    def sleep(self,n):self.now+=n


def test_editorial_main_preferred_over_tiny_article_and_media_are_inert():
    parser=fetch.InertText(500)
    parser.feed('<header>Header '+('navigation '*100)+'</header><article>Teaser card.</article><main><article>Actual primary editorial evidence.</article><figure>Other owner credit.<figcaption>Third-party photograph.</figcaption></figure><picture>Picture credit.</picture><video>Video credit.</video><audio>Audio credit.</audio><aside>Related cards.</aside></main><footer>Terms and other links.</footer>')
    assert parser.text()=='Actual primary editorial evidence.'
    assert 'github.com/arupcsedu/tulshe' in fetch.USER_AGENT


def test_body_fallback_and_late_retention_metadata_are_still_checked():
    parser=fetch.InertText(30);parser.feed('<p>Ordinary body evidence longer than cap.</p><meta name="robots" content="noarchive">')
    assert parser.text()=='Ordinary body evidence longer '
    assert parser.capture_forbidden


def test_applicable_robot_rates_ignore_other_bots_and_support_fractional_delay():
    lines=['User-agent: OtherBot','Crawl-delay: nonsense','User-agent: *','Allow: /','Crawl-delay: 0.5','Request-rate: 2/3']
    assert fetch._polite_interval(lines)==1.5
    with pytest.raises(ResearchError):fetch._polite_interval(['User-agent: *','Request-rate:0/3'])


def test_robot_rate_cached_per_window_and_honored_before_every_page():
    clock=Clock();calls=[]
    def request(url,**kwargs):
        calls.append((url,clock.now))
        return (200,{},b'User-agent: *\nAllow: /\nCrawl-delay: 2\nRequest-rate: 1/3\n')if url.endswith('/robots.txt')else(200,{'content-type':'text/plain'},b'Primary source editorial evidence.')
    with patch.object(fetch.time,'monotonic',clock.monotonic),patch.object(fetch.time,'sleep',clock.sleep):
        client=fetch.GuardedFetcher([fetch.SourcePolicy('alpha.example','Fixture CC0')],request=request)
        client.fetch('https://alpha.example/one');client.fetch('https://alpha.example/two')
    assert [url for url,_ in calls]==['https://alpha.example/robots.txt','https://alpha.example/one','https://alpha.example/two']
    assert calls[1][1]>=3 and calls[2][1]-calls[1][1]>=3


def test_cancel_and_deadline_during_rate_wait_do_not_send_page():
    for cancelled,seconds,code in [(lambda c:c.now>=.2,30,'CANCELLED'),(lambda c:False,1,'DEADLINE')]:
        clock=Clock();calls=[]
        def request(url,**kwargs):calls.append(url);return 200,{},b'User-agent: *\nAllow: /\nCrawl-delay: 5\n'
        with patch.object(fetch.time,'monotonic',clock.monotonic),patch.object(fetch.time,'sleep',clock.sleep):
            client=fetch.GuardedFetcher([fetch.SourcePolicy('alpha.example','Fixture CC0')],request=request)
            with pytest.raises(ResearchError)as error:client.fetch('https://alpha.example/one',cancelled=lambda:cancelled(clock),max_seconds=seconds)
        assert error.value.code==code and calls==['https://alpha.example/robots.txt']


@pytest.mark.parametrize('status,headers',[(429,{}),(429,{'retry-after':'10'}),(503,{'retry-after':'Thu, 01 Jan 2037 00:00:00 GMT'})])
def test_rate_response_blocks_further_same_host_in_window_but_not_other_hosts(status,headers):
    calls=[]
    def request(url,**kwargs):
        calls.append(url)
        if url.endswith('/robots.txt'):return 404,{},b''
        if 'alpha.example'in url:return status,headers,b''
        return 200,{'content-type':'text/plain'},b'Other approved primary evidence.'
    client=fetch.GuardedFetcher([fetch.SourcePolicy(host,'Fixture CC0')for host in ('alpha.example','beta.example')],request=request)
    for path in ('one','two'):
        with pytest.raises(ResearchError)as error:client.fetch('https://alpha.example/'+path)
        assert error.value.code=='SOURCE_RATE_LIMIT'
    assert len(calls)==2
    assert client.fetch('https://beta.example/one')['passage']=='Other approved primary evidence.'
    assert len(calls)==4


def test_only_source_declared_valid_publication_metadata_is_preserved():
    parser=fetch.InertText(500)
    parser.feed('<meta property="article:modified_time" content="2026-12-03T00:00:00Z"><meta property="article:published_time" content="2020-04-14T12:30:00Z"><main>Editorial text.</main>')
    value=fetch.publication_metadata(parser.publication_candidates)
    assert value['published_at']=='2020-04-14T12:30:00+00:00' and value['qualified']is False
    assert value['status']=='source_declared' and value['precision']=='timestamp'
    assert fetch.publication_metadata([('datepublished','2018-02-03')])=={'method':'source-declared-html-v1','status':'source_declared','qualified':False,'field':'datepublished','precision':'date','date':'2018-02-03'}
    assert fetch.publication_metadata([('datepublished','not-a-date')])['status']=='unknown'
    assert fetch.publication_metadata([('datepublished','2018-02-03'),('datepublished','2020-02-03')])['status']=='ambiguous'


def test_repeated_matching_robot_groups_keep_the_strictest_rate():
    lines=['User-agent: TulsheResearch','Crawl-delay: 1','','User-agent: OtherBot','Crawl-delay: 900','','User-agent: TulsheResearch','Request-rate: 1/4']
    assert fetch._polite_interval(lines)==4
