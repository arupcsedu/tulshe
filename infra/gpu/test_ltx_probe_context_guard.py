"""CPU-only physical-PID ownership tests; no actual NVML/Docker calls."""
import subprocess
import pytest

from infra.gpu import ltx_campaign_probe as probe
from infra.gpu.test_ltx_campaign_probe import preparing_fixture


def query(monkeypatch,values):
    calls=[];responses=iter(values)
    def read(command,**kwargs):
        calls.append((command,kwargs))
        assert command==['nvidia-smi','-i','4','--query-compute-apps=pid','--format=csv,noheader,nounits']
        assert kwargs['timeout']==10 and kwargs['stderr']==subprocess.PIPE
        result=next(responses)
        if isinstance(result,BaseException):raise result
        return result
    monkeypatch.setattr(probe.subprocess,'check_output',read)
    return calls


def top(docker,result):
    calls=[]
    def call(method,path,**kwargs):
        calls.append((method,path,kwargs))
        assert method=='GET'and path=='/containers/preserved-cell/top'and kwargs=={'params':{'ps_args':'-eo pid'}}
        if isinstance(result,BaseException):raise result
        return result
    docker.call=call
    return calls


def assert_no_eviction(tmp_path,gpu,docker,state):
    assert state['peer_evicted']is False and state['start_sent']is False
    assert docker.created==docker.started==0
    assert 'peer_stop_sent'not in gpu.events and 'persistent_fault'not in gpu.events
    assert not(tmp_path/'custody-intent.json').exists()


def test_foreign_non_docker_host_pid_blocks_before_stop_or_journal(tmp_path,monkeypatch):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,['3203820\n']);top(docker,{'Titles':['PID'],'Processes':[['1000'],['1001']]})
    with pytest.raises(ValueError,match='FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION'):
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert_no_eviction(tmp_path,gpu,docker,state)


@pytest.mark.parametrize('contexts',[['',''],['\n',' \n'],['1000\n','1000\n']])
def test_cold_or_warm_exact_prior_owned_pids_are_allowed(tmp_path,monkeypatch,contexts):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    calls=query(monkeypatch,contexts);tops=top(docker,{'Titles':['PID'],'Processes':[['1000'],['1001']]})
    monkeypatch.setattr(probe,'wait_drained',lambda *_:None)
    value=probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert len(calls)==2 and len(tops)==1 and state['peer_evicted']is True
    assert value['physical_context_guard']['allowed_prior_host_pids']==[1000,1001]
    assert value['physical_context_guard']['local_proc_namespace_used']is False
    assert docker.created==docker.started==0


@pytest.mark.parametrize('raw',['N/A\n','Failed to initialize NVML','1000,2000\n','1000\n\n',
    '1000\n1000\n','0\n','-1\n','2147483648\n',b'1000\n'])
def test_malformed_or_unreadable_physical_pid_query_never_evicts(tmp_path,monkeypatch,raw):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,[raw]);top(docker,{'Titles':['PID'],'Processes':[['1000']]})
    with pytest.raises(ValueError,match='PHYSICAL_CONTEXT_QUERY_MALFORMED'):
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert_no_eviction(tmp_path,gpu,docker,state)


@pytest.mark.parametrize('failure',[OSError('No executable'),subprocess.TimeoutExpired('nvidia-smi',10),
    subprocess.CalledProcessError(1,'nvidia-smi')])
def test_failed_context_query_is_not_idle(tmp_path,monkeypatch,failure):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,[failure]);top(docker,{'Titles':['PID'],'Processes':[['1000']]})
    with pytest.raises(ValueError,match='PHYSICAL_CONTEXT_QUERY_UNAVAILABLE'):
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert_no_eviction(tmp_path,gpu,docker,state)


@pytest.mark.parametrize('response',[None,{}, {'Titles':['PID','COMMAND'],'Processes':[['1000','private-argument']]},
    {'Titles':['PID'],'Processes':[]},{'Titles':['PID'],'Processes':[['not-a-pid']]},
    {'Titles':['PID'],'Processes':[['1000'],['1000']]},RuntimeError('private daemon message')])
def test_unreadable_or_malformed_prior_top_cannot_establish_ownership(tmp_path,monkeypatch,response):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,['']);top(docker,response)
    with pytest.raises(ValueError,match='PRIOR_CONTAINER_TOP')as caught:
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert 'private'not in str(caught.value)
    assert_no_eviction(tmp_path,gpu,docker,state)


def test_new_foreign_context_between_snapshots_blocks_before_eviction(tmp_path,monkeypatch):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,['1000\n','1000\n3203822\n']);top(docker,{'Titles':['PID'],'Processes':[['1000']]})
    with pytest.raises(ValueError,match='FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION'):
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert_no_eviction(tmp_path,gpu,docker,state)


def test_no_prior_container_has_no_allowed_compute_contexts(monkeypatch):
    query(monkeypatch,['3203821\n'])
    class Docker:
        def call(self,*a,**kw):pytest.fail('No owned prior container exists to inspect')
    with pytest.raises(ValueError,match='FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION'):
        probe.assert_pre_eviction_contexts(Docker(),None)


def test_genuinely_empty_device_without_prior_can_pass(monkeypatch):
    query(monkeypatch,['',''])
    value=probe.assert_pre_eviction_contexts(None,None)
    assert value['allowed_prior_host_pids']==value['confirmed_compute_host_pids']==[]


def test_foreign_start_after_guard_still_requires_strict_drain_and_fences(tmp_path,monkeypatch):
    gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
    query(monkeypatch,['','']);top(docker,{'Titles':['PID'],'Processes':[['1000']]})
    def race(_):raise ValueError('PROBE_PREPARATION_DRAIN_UNCONFIRMED')
    monkeypatch.setattr(probe,'wait_drained',race)
    with pytest.raises(ValueError,match='DRAIN_UNCONFIRMED'):
        with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
    assert state['peer_evicted']is True and state['start_sent']is False
    assert docker.created==docker.started==0 and 'hardware_checked'not in gpu.events
    assert gpu.events[-2:]==['persistent_fault','maintenance_released']
