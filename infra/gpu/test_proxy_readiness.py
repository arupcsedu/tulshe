"""Cold proxy readiness with CPU doubles; no network, Docker or GPU calls."""
from copy import deepcopy
import json
import os
from types import SimpleNamespace

import httpx
import pytest

from infra.gpu import two_a100 as deploy


@pytest.fixture
def proxy_case(tmp_path,monkeypatch):
    monkeypatch.setattr(deploy,'ROOT',tmp_path)
    monkeypatch.setattr(deploy,'STATE',tmp_path/'state')
    token=tmp_path/'service.token';token.write_text('synthetic-private-proxy-token-'+'x'*40);token.chmod(0o600)
    row={'Image':'sha256:'+'a'*64,
         'Config':{'Env':['TULSHE_STORY_TOKEN_FILE=/run/service.token']},
         'Mounts':[{'Destination':'/run/service.token','Source':str(token),'RW':False}],
         'HostConfig':{'NetworkMode':'synthetic-private'},
         'NetworkSettings':{'Networks':{'synthetic-private':{'IPAddress':'10.20.0.2'}}}}
    events=[];clock={'now':0};state={'exit':None};calls=[]
    class Process:
        pid=os.getpid()  # Read this owned test process's actual start ticks only.
        def poll(self):events.append('poll');return state['exit']
        def wait(self,timeout):events.append(('wait',timeout));return 0
    process=Process()
    def popen(command,**kwargs):
        events.append(('spawn',command,kwargs))
        assert kwargs['start_new_session'] is True
        return process
    def stop(port):events.append(('stop',port))
    monkeypatch.setattr(deploy.subprocess,'Popen',popen)
    monkeypatch.setattr(deploy,'stop_proxy',stop)
    monkeypatch.setattr(deploy.time,'monotonic',lambda:clock['now'])
    monkeypatch.setattr(deploy.time,'sleep',lambda seconds:clock.update(now=clock['now']+seconds))
    docker=SimpleNamespace(network=lambda name:{'Internal':True,'IPAM':{'Config':[{'Subnet':'10.20.0.0/24'}]}})
    case={'row':row,'docker':docker,'events':events,'clock':clock,'state':state,'calls':calls,
          'process':process,'token':token.read_text()}
    return case


def client_double(monkeypatch,case,handler,key='story-wan'):
    class Client:
        def __init__(self,**kwargs):
            assert kwargs['headers']=={'Authorization':'Bearer '+case['token']}
            assert kwargs['trust_env'] is False and kwargs['follow_redirects'] is False
            assert kwargs['timeout']<=1
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def get(self,url,**kwargs):
            assert 0<kwargs['timeout']<=1
            record=deploy.STATE/'proxies'/key/'proxy.json'
            # The real custody record must exist before any route is queried.
            value=json.loads(record.read_text());assert value['pid']==case['process'].pid and value['start_ticks']
            case['calls'].append(url)
            return handler(url)
    monkeypatch.setattr(deploy.httpx,'Client',Client)


def native_health(case,**patch):
    return httpx.Response(200,json={'ready':True,'runtime_image_digest':case['row']['Image'],**patch})


def test_start_waits_for_authenticated_forwarded_health_after_bind_race(proxy_case,monkeypatch):
    case=proxy_case;original=deepcopy(case['row'])
    def handler(_url):
        if len(case['calls'])==1:raise httpx.ConnectError('Synthetic unbound proxy')
        return native_health(case)
    client_double(monkeypatch,case,handler)
    deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert case['calls']==['http://127.0.0.1:18121/healthz']*2
    assert case['clock']['now']==.1 and case['row']==original
    assert [event for event in case['events']if isinstance(event,tuple)and event[0]=='stop']==[('stop',18121)]
    assert len([event for event in case['events']if isinstance(event,tuple)and event[0]=='spawn'])==1


def test_text_proxy_waits_for_health_and_nonempty_models(proxy_case,monkeypatch):
    case=proxy_case
    def handler(url):
        if url.endswith('/health'):return httpx.Response(200,text='OK')
        return httpx.Response(200,json={'data':[] if len(case['calls'])==2 else [{'id':'synthetic-text-model'}]})
    client_double(monkeypatch,case,handler,key='text')
    deploy.start_proxy(case['docker'],'text',case['row'])
    assert case['calls']==['http://127.0.0.1:18000/health','http://127.0.0.1:18000/v1/models']*2
    assert case['clock']['now']==.1


def test_never_bound_proxy_times_out_and_uses_existing_owned_cleanup(proxy_case,monkeypatch):
    case=proxy_case
    def unavailable(_url):raise httpx.ConnectError('Synthetic bind never completed')
    client_double(monkeypatch,case,unavailable)
    with pytest.raises(TimeoutError,match='loopback proxy'):
        deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert 15<=case['clock']['now']<=15.001 and len(case['calls'])<=151
    assert [event for event in case['events']if isinstance(event,tuple)and event[0]=='stop']==[('stop',18121)]*2
    assert case['events'][-1]==('wait',5)


def test_exited_proxy_never_queries_or_publishes_a_route(proxy_case,monkeypatch):
    case=proxy_case;case['state']['exit']=1
    client_double(monkeypatch,case,lambda _url:pytest.fail('Exited child queried a listener'))
    with pytest.raises(RuntimeError,match='exited before readiness'):
        deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert case['calls']==[] and case['clock']['now']==0
    assert case['events'][-2:]==[('stop',18121),('wait',5)]


def test_wrong_native_image_is_never_published_and_owned_proxy_is_cleaned(proxy_case,monkeypatch):
    case=proxy_case
    client_double(monkeypatch,case,lambda _url:native_health(case,runtime_image_digest='sha256:'+'b'*64))
    with pytest.raises(RuntimeError,match='image health differs'):
        deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert case['clock']['now']==0 and len(case['calls'])==1
    assert case['events'][-2:]==[('stop',18121),('wait',5)]


@pytest.mark.parametrize('status',[401,302,503])
def test_unauthorized_redirected_or_unhealthy_route_cannot_grant_readiness(proxy_case,monkeypatch,status):
    case=proxy_case
    client_double(monkeypatch,case,lambda _url:httpx.Response(status,json={'ready':True,'runtime_image_digest':case['row']['Image']}))
    with pytest.raises(TimeoutError):deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert case['events'][-2:]==[('stop',18121),('wait',5)]


def test_proxy_exit_during_health_response_is_not_reported_ready(proxy_case,monkeypatch):
    case=proxy_case
    def handler(_url):case['state']['exit']=2;return native_health(case)
    client_double(monkeypatch,case,handler)
    with pytest.raises(RuntimeError,match='exited before readiness'):
        deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert len(case['calls'])==1 and case['events'][-2:]==[('stop',18121),('wait',5)]


def test_health_arriving_after_deadline_cannot_publish_proxy_ready(proxy_case,monkeypatch):
    case=proxy_case
    def handler(_url):case['clock']['now']=15;return native_health(case)
    client_double(monkeypatch,case,handler)
    with pytest.raises(TimeoutError):
        deploy.start_proxy(case['docker'],'story-wan',case['row'])
    assert len(case['calls'])==1 and case['events'][-2:]==[('stop',18121),('wait',5)]
