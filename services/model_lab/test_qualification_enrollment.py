"""Pure orchestration controls; synthetic adapters are not native evidence."""
from contextlib import contextmanager
import pytest
from . import qualification_enrollment as worker


def install(monkeypatch,*,count=110):
 row={'id':'synthetic-original','status':'running','worker_id':'original-worker','lease_token':'original-token',
  'config':{'inputs':{'slots':[{'sample_id':'synthetic-'+str(i)}for i in range(count)]}}}
 events=[];active={'count':0}
 @contextmanager
 def transaction():yield object()
 monkeypatch.setattr(worker,'transaction',transaction)
 monkeypatch.setattr(worker.api,'source_digest',lambda:'a'*64)
 monkeypatch.setattr(worker.api,'current',lambda *a,**k:row)
 monkeypatch.setattr(worker.api,'heartbeat',lambda *a:None)
 monkeypatch.setattr(worker.api,'start_pair',lambda original,slot:events.append(('start',slot['sample_id']))or{'id':slot['sample_id']})
 def create(original,phase,guard):
  guard();active['count']+=1;assert active['count']==1
  events.append(('real_parent_enrolled_before_jobs',phase['id']));return {'id':phase['id']}
 monkeypatch.setattr(worker.api,'create_parent',create)
 monkeypatch.setattr(worker.api,'wait_parent',lambda original,parent,guard:events.append(('observe_original_jobs',parent['id']))or{'synthetic_boundary':True})
 def finish(original,phase,receipt):
  assert receipt['synthetic_boundary']is True;events.append(('finish',phase['id']));active['count']-=1
 monkeypatch.setattr(worker.api,'finish_pair',finish)
 monkeypatch.setattr(worker.api,'complete',lambda original:{'synthetic_boundary':True,'qualified_metric_issued':False})
 monkeypatch.setattr(worker.api,'incomplete',lambda original,reason:events.append(('incomplete',original['id'],reason)))
 return row,events,active


def test_full_110_group_path_is_sequential_without_generic_catalog_rotation(monkeypatch):
 row,events,active=install(monkeypatch)
 result=worker.execute(row)
 assert result['qualified_metric_issued']is False and active['count']==0
 assert len(events)==440
 for index,slot in enumerate(row['config']['inputs']['slots']):
  assert events[4*index:4*index+4]==[(name,slot['sample_id'])for name in
   ['start','real_parent_enrolled_before_jobs','observe_original_jobs','finish']]


def test_consumed_claim_revoked_before_first_guard_is_terminal(monkeypatch):
 row,events,_=install(monkeypatch,count=2)
 def revoked(*a,**k):raise ValueError('synthetic-revocation')
 monkeypatch.setattr(worker.api,'current',revoked)
 with pytest.raises(ValueError,match='synthetic-revocation'):worker.execute(row)
 assert len(events)==1 and events[0][:2]==('incomplete','synthetic-original')


def test_original_parent_veto_never_runs_next_slot_or_replacement(monkeypatch):
 row,events,_=install(monkeypatch,count=2)
 def veto(*a,**k):raise ValueError('synthetic-genuine-parent-veto')
 monkeypatch.setattr(worker.api,'wait_parent',veto)
 with pytest.raises(ValueError,match='genuine-parent-veto'):worker.execute(row)
 assert [e[0]for e in events]==['start','real_parent_enrolled_before_jobs','incomplete']
