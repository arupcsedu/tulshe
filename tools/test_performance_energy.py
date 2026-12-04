"""Injected observations only; no NVML library, GPU, API, SQL or subprocess probe."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

spec=importlib.util.spec_from_file_location('energy_under_test',Path(__file__).with_name('performance_energy.py'))
e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e)
UUIDS={0:'GPU-00000000-0000-4000-8000-000000000001',4:'GPU-00000000-0000-4000-8000-000000000002'}
BOOT='00000000-0000-4000-8000-000000000003'

class Clock:
    def __init__(self):self.t=100.;self.wall_jump=0
    def now(self):return self.t
    def wall(self):return 1800000000+self.t+self.wall_jump
    def sleep(self,n):self.t+=n

class Probe:
    def __init__(self,clock,change=None):self.clock=clock;self.calls=0;self.change=change
    def __call__(self,timeout):
        assert 0<timeout<=5;self.calls+=1;self.clock.t+=.01
        rows=[{'physical_device':p,'uuid':u,'clock_id':BOOT,'monotonic':self.clock.t,
          'read_started_monotonic':self.clock.t-.005,'read_finished_monotonic':self.clock.t,'wall_time':self.clock.wall(),
          'total_energy_mj':self.calls*100000,'energy_code':0,'power_mw':100000,'power_code':0}for p,u in UUIDS.items()]
        if self.change:self.change(rows,self.calls,self.clock)
        return rows

@pytest.fixture
def run(tmp_path):
    tmp_path.chmod(0o700)
    def execute(change=None,**kwargs):
        clock=Clock();probe=Probe(clock,change);path=tmp_path/('session-'+str(len(list(tmp_path.iterdir()))))
        value=e.run_session(path,UUIDS,enabled=True,seconds=2,interval=.5,max_gap=1,probe=probe,
          clock=clock.now,wall=clock.wall,boot=lambda:BOOT,sleep=clock.sleep,**kwargs)
        return value,path,probe
    return execute

def test_valid_counter_and_power_measurements_keep_distinct_whole_window_scope(run):
    r,path,probe=run();assert r['status']=='PASS'and r['sample_rounds']==4
    for d in r['devices']:
        assert d['validated_counter_energy_joules']==300
        assert d['validated_counter_energy_kwh']==300/3600000
        assert d['sampled_power_trapezoid_joules']==pytest.approx(153)
    assert all(r['scope'][k]is None for k in('actual_cost','pue','node_energy_joules','per_request_energy_joules'))
    assert not r['scope']['kernel_time_inferred']and not r['scope']['economic_qualified']
    assert stat.S_IMODE(path.stat().st_mode)==0o700
    assert all(stat.S_IMODE((path/name).stat().st_mode)==0o600 for name in('samples.ndjson','manifest.json'))
    assert r['samples_file']['sha256']==e.sha((path/'samples.ndjson').read_bytes())

@pytest.mark.parametrize('field,rc', [('energy',3),('energy',999),('power',3),('power',999)])
def test_unsupported_or_failed_values_remain_null_not_zero(run,field,rc):
    def change(rows,n,clock):
        for row in rows:row[field+'_code']=rc;row['total_energy_mj'if field=='energy'else'power_mw']=None
    r,_,_=run(change);assert r['status']=='PARTIAL'
    for d in r['devices']:
        assert d['validated_counter_energy_joules']is None if field=='energy'else d['sampled_power_trapezoid_joules']is None
        assert d[field+'_status_counts']=={'unsupported'if rc==3 else'error':4}

def test_counter_reset_invalidates_whole_counter_result_but_not_power_trace(run):
    def change(rows,n,clock):
        if n>=3:
            for row in rows:row['total_energy_mj']=(n-2)*1000
    r,_,_=run(change);assert r['issues']['ENERGY_COUNTER_RESET']==2
    assert all(d['validated_counter_energy_joules']is None for d in r['devices'])
    assert all(d['sampled_power_trapezoid_joules']is not None for d in r['devices'])

def test_identity_change_stops_without_sampling_another_device(run):
    def change(rows,n,clock):
        if n==2:rows[1]['uuid']='GPU-00000000-0000-4000-8000-000000000099'
    r,_,probe=run(change);assert r['status']=='FAIL'and probe.calls==2 and r['stop_reason']=='identity_changed'
    assert r['devices'][1]['validated_counter_energy_joules']is None

def test_sample_gap_is_explicit_and_prevents_strict_energy_or_power_integration(run):
    def change(rows,n,clock):
        if n==1:clock.t+=1.1
    r,_,_=run(change);assert r['issues']['SAMPLE_GAP']==2
    assert all(d['validated_counter_energy_joules']is None and d['sampled_power_trapezoid_joules']is None for d in r['devices'])

def test_probe_failure_is_preserved_with_no_invented_rows(tmp_path):
    tmp_path.chmod(0o700);clock=Clock()
    def unavailable(timeout):raise e.SampleError('NVML_PROBE_TIMEOUT')
    r=e.run_session(tmp_path/'failed',UUIDS,enabled=True,seconds=1,probe=unavailable,clock=clock.now,wall=clock.wall,boot=lambda:BOOT,sleep=clock.sleep)
    assert r['status']=='FAIL'and r['sample_rounds']==0 and r['issues']['NVML_PROBE_TIMEOUT']==1
    assert r['samples_file']['bytes']==0

def test_clock_boot_change_cannot_be_labeled_same_window(tmp_path):
    tmp_path.chmod(0o700);clock=Clock();probe=Probe(clock);calls=0
    def boot():
        nonlocal calls;calls+=1;return BOOT if calls<3 else '00000000-0000-4000-8000-000000000004'
    r=e.run_session(tmp_path/'boot',UUIDS,enabled=True,seconds=1,probe=probe,clock=clock.now,wall=clock.wall,boot=boot,sleep=clock.sleep)
    assert r['status']=='FAIL'and not r['same_boot']and r['issues']['HOST_BOOT_CHANGED']>=1
    assert all(d['validated_counter_energy_joules']is None for d in r['devices'])

@pytest.mark.parametrize('expected,kwargs', [({1:UUIDS[0],4:UUIDS[4]},{}),({0:UUIDS[0],4:UUIDS[0]},{}),
    (UUIDS,{'seconds':7201}),(UUIDS,{'interval':.01}),(UUIDS,{'seconds':7200,'interval':.1}),
    (UUIDS,{'max_samples':True}),(UUIDS,{'max_gap':.01})])
def test_bounds_fail_before_probe_or_output_creation(tmp_path,expected,kwargs):
    tmp_path.chmod(0o700)
    def forbidden(timeout):raise AssertionError('Must not probe')
    with pytest.raises(e.SampleError):e.run_session(tmp_path/'new',expected,enabled=True,probe=forbidden,**kwargs)
    assert not(tmp_path/'new').exists()

def test_missing_optin_and_existing_or_symlink_output_are_rejected(tmp_path):
    tmp_path.chmod(0o700)
    with pytest.raises(e.SampleError,match='OPT_IN'):e.run_session(tmp_path/'new',UUIDS)
    old=tmp_path/'old';old.mkdir(mode=0o700);link=tmp_path/'link';link.symlink_to(old)
    for path in(old,link):
        with pytest.raises(e.SampleError,match='NEW_PRIVATE'):e.run_session(path,UUIDS,enabled=True)

def test_wall_clock_jump_is_disclosed_without_replacing_monotonic_measurement(run):
    def change(rows,n,clock):
        if n==2:clock.wall_jump=300
    r,_,_=run(change);assert not r['wall_clock_consistent']and r['wall_monotonic_drift_seconds']==pytest.approx(300)
    assert r['devices'][0]['validated_counter_energy_joules']==300

def test_cli_without_explicit_optin_performs_no_nvml_or_output_action(tmp_path):
    env={**os.environ};env.pop(e.OPT_IN,None);target=tmp_path/'not-created'
    result=subprocess.run([sys.executable,str(Path(e.__file__)),'--output',str(target),'--gpu0-uuid',UUIDS[0],'--gpu4-uuid',UUIDS[4]],env=env,capture_output=True,text=True,timeout=10)
    assert result.returncode==2 and 'EXPLICIT_ENERGY_OPT_IN_REQUIRED'in result.stdout and not target.exists()
