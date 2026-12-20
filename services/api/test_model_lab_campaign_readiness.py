"""Synthetic read-only readiness transport; no scientific approval is created."""
from types import SimpleNamespace
import pytest
from . import model_lab_campaigns as flow,model_lab_campaign_final as final,model_lab_production as production

class Empty:
 def fetchall(self):return []
class Connection:
 def execute(self,*args):return Empty()

@pytest.fixture
def world(monkeypatch):
 row={'id':'synthetic-campaign','head_epoch':1};matrix={'content':{'comparisons':[],'matrix_digest':'a'*64}}
 monkeypatch.setattr(flow.lab,'scope',lambda *a,**k:({'user_id':'synthetic-operator'},{'id':'synthetic-workspace'}))
 monkeypatch.setattr(flow.core,'_find',lambda *a:row)
 monkeypatch.setattr(flow.core,'_receipts',lambda *a:[])
 monkeypatch.setattr(flow.curriculum,'derive',lambda *a:{'prerequisites':[]})
 monkeypatch.setattr(flow,'_source_reviews',lambda *a:{'approve':3,'reject':0,'needs_correction':0,'review_ids':[]})
 monkeypatch.setattr(flow,'_matrix',lambda *a:matrix)
 monkeypatch.setattr(flow,'scientific_scope',lambda *a,**k:{})
 monkeypatch.setattr(flow,'dispatch_profile',lambda:None)
 monkeypatch.setattr(production,'planning_preflight',lambda *a:None)
 monkeypatch.setattr(flow.core,'_authorization',lambda *a:{'can_setup':True})
 monkeypatch.setattr(flow,'engineering',lambda *a:{})
 return SimpleNamespace(conn=Connection(),row=row,matrix=matrix,calls=[])


def test_final_readiness_recomputes_full_canonical_metadata_not_run_status(world,monkeypatch):
 w=world
 monkeypatch.setattr(final,'metadata_plan',lambda conn,row,*,matrix:w.calls.append((conn,row,matrix))or{'synthetic_only':True})
 result=flow.readiness(w.conn,None,w.row['id'])
 assert result['final_evaluation']=={'ready':True,'blocker':None}
 assert w.calls==[(w.conn,w.row,w.matrix)]
 monkeypatch.setattr(final,'metadata_plan',lambda *a,**k:(_ for _ in()).throw(ValueError('ACTUAL_FULL_RESULTS_MISSING')))
 assert flow.readiness(w.conn,None,w.row['id'])['final_evaluation']['ready']is False


def test_final_metadata_not_called_before_normal_blockers_clear(world,monkeypatch):
 monkeypatch.setattr(flow,'_source_reviews',lambda *a:{'approve':0,'reject':0,'needs_correction':0,'review_ids':[]})
 monkeypatch.setattr(final,'metadata_plan',lambda *a,**k:pytest.fail('No final plan before source review.'))
 result=flow.readiness(world.conn,None,world.row['id'])
 assert result['final_evaluation']=={'ready':False,'blocker':'independent_source_reviews'}


def test_public_run_distinguishes_validation_and_final_operation():
 row={key:'synthetic'for key in('id','campaign_id','head_epoch','request_id','config_sha256','status','cancel_requested','error_code','created_at','started_at','finished_at')}
 row['config']={'device':0,'budget':{},'agents':[]}
 assert flow._public(Connection(),row)['operation']=='validation'
 row['config']['operation']='final_heldout'
 assert flow._public(Connection(),row)['operation']=='final_heldout'
