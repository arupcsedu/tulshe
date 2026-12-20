"""Actual wrapper ordering with labelled synthetic storage/model boundaries."""
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from services.api import model_lab_coordinator_timing as timing
from services.api.test_model_lab_phase_timing import Result


@pytest.mark.parametrize('fault',[None,'collector','core'])
def test_campaign_original_clock_precedes_lane_and_closes_after_output_commit(monkeypatch,fault):
 from . import campaign_worker as worker
 trace=[];run={'id':'synthetic-run','config':{}}
 attempt={'id':'synthetic-attempt','comparison_id':'S02','status':'pending','config':{'native_config':None}}
 class DB:
  def execute(self,sql,args=()):
   if sql.startswith('SELECT * FROM model_lab_campaign_attempts'):return Result([attempt])
   if sql.startswith('UPDATE model_lab_campaign_attempts'):trace.append('output-terminal-commit');return Result([])
   if sql.startswith('SELECT 1 FROM model_lab_campaign_attempts'):return Result([{'pending':True}])
   pytest.fail(sql)
 @contextmanager
 def tx():yield DB()
 @contextmanager
 def lease(_):yield lambda:None
 monkeypatch.setattr(worker,'transaction',tx);monkeypatch.setattr(worker,'lease',lease)
 monkeypatch.setattr(worker.campaign,'effective_attempt',lambda *a:attempt)
 monkeypatch.setattr(worker.campaign,'authority',lambda *a:None)
 monkeypatch.setattr(worker.campaign,'_event',lambda *a:trace.append('canonical-event'))
 monkeypatch.setattr(worker.campaign,'finish',lambda *a,**k:trace.append('run-finished'))
 def begin(*_):
  trace.append('clock-before-work')
  if fault=='collector':raise ValueError('COORDINATOR_SYNTHETIC_OPTIONAL_FAILURE')
  return 'original-ticket'
 monkeypatch.setattr(timing,'begin_comparison',begin)
 monkeypatch.setattr(timing,'finish',lambda ticket:trace.append('clock-finish:'+str(ticket)))
 monkeypatch.setattr(timing,'incomplete',lambda ticket:trace.append('clock-incomplete:'+str(ticket)))
 lane=SimpleNamespace(acquire=lambda _:trace.append('lane-acquire'),release=lambda:trace.append('lane-release'),
  cleanup=lambda:trace.append('lane-cleanup'))
 class Orchestrator:
  def __init__(self,*_):pass
  def execute(self,callback):
   trace.append('original-agent-planning')
   if fault=='core':raise ValueError('SYNTHETIC_CORE_FAILURE')
   return callback()
 if fault=='core':
  with pytest.raises(ValueError,match='SYNTHETIC_CORE_FAILURE'):
   worker.execute(run,pairs=lambda *a:trace.append('native-pairs'),orchestrator=Orchestrator,lane=lane)
  assert trace.index('lane-cleanup')<trace.index('clock-incomplete:original-ticket')
  assert not any(value.startswith('clock-finish:')for value in trace)
 else:
  worker.execute(run,pairs=lambda *a:trace.append('native-pairs'),orchestrator=Orchestrator,lane=lane)
  assert trace.index('clock-before-work')<trace.index('lane-acquire')<trace.index('original-agent-planning')
  expected='clock-finish:None'if fault=='collector'else'clock-finish:original-ticket'
  assert trace.index('native-pairs')<trace.index('canonical-event')<trace.index(expected)<trace.index('run-finished')
  assert trace[trace.index('output-terminal-commit')-1]=='lane-release'


@pytest.mark.parametrize('outcome',['input_blocked','completed','failure','collector'])
def test_safety_original_case_clock_brackets_real_case_dispatch_without_retry(monkeypatch,outcome):
 from . import campaign_safety as worker
 trace=[];run={'id':'synthetic-run'}
 @contextmanager
 def tx():yield object()
 monkeypatch.setattr(worker,'transaction',tx)
 monkeypatch.setattr(worker.safety,'admit',lambda _:{'config':{'inputs':{'cases':[{'case_id':'original-case'}]}}})
 def begin(*_):
  trace.append('clock-intent')
  if outcome=='collector':raise ValueError('COORDINATOR_OPTIONAL_UNAVAILABLE')
  return 'original-ticket'
 monkeypatch.setattr(timing,'begin_safety_case',begin)
 monkeypatch.setattr(timing,'finish',lambda _:trace.append('clock-terminal'))
 monkeypatch.setattr(timing,'incomplete',lambda _:trace.append('clock-incomplete'))
 def scan(*_):
  trace.append('original-scan')
  if outcome=='failure':raise ValueError('ORIGINAL_SCANNER_UNAVAILABLE')
  return {'status':'input_blocked'if outcome=='input_blocked'else'input_allowed'}
 monkeypatch.setattr(worker.safety,'scan_input',scan)
 monkeypatch.setattr(worker.safety,'prepare_parent',lambda *a:trace.append('original-parent'))
 monkeypatch.setattr(worker.safety,'complete_case',lambda *a:trace.append('original-case-terminal')or{'status':'completed'})
 monkeypatch.setattr(worker.safety,'report',lambda *a:{'all_cases_resolved':True})
 if outcome=='failure':
  with pytest.raises(ValueError,match='ORIGINAL_SCANNER_UNAVAILABLE'):worker.execute(run,lambda:None)
  assert trace==['clock-intent','original-scan','clock-incomplete']
 else:
  assert worker.execute(run,lambda:None)['all_cases_resolved']is True
  assert trace[:2]==['clock-intent','original-scan']and trace[-1]=='clock-terminal'
  assert trace.count('original-scan')==1
  assert ('original-parent'in trace)==(outcome!='input_blocked')


def test_api_worker_acks_after_observability_without_hiding_lost_lease(monkeypatch):
 from services.api import worker,model_lab_phase_timing as phase
 from observability import telemetry
 trace=[]
 monkeypatch.setattr(timing,'worker_begin',lambda _:'original-coordinator')
 monkeypatch.setattr(phase,'worker_begin',lambda _:'original-phase')
 monkeypatch.setattr(telemetry,'job_started',lambda _:'synthetic-telemetry')
 monkeypatch.setattr(telemetry,'job_finished',lambda *a,**k:trace.append('observability'))
 @contextmanager
 def tx():yield object()
 monkeypatch.setattr(worker,'transaction',tx)
 monkeypatch.setattr(worker.jobs,'internal_job',lambda *a:{'state':'completed','charged_credits':20,'result':{}})
 monkeypatch.setattr(worker,'_execute',lambda job,lost:lost.set())
 def coordinator(*_,**flags):trace.append(('coordinator',flags))
 monkeypatch.setattr(timing,'worker_finish',coordinator)
 monkeypatch.setattr(phase,'worker_finish',lambda *a,**k:trace.append('phase-last'))
 worker.execute({'id':'synthetic','workspace_id':'synthetic-workspace','payload':{}})
 assert trace==['observability',('coordinator',{'lost':True,'heartbeat_alive':False,'failed':False}),'phase-last']
