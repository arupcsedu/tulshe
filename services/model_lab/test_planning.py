"""Canonical consumed-cycle recovery; no controller or model calls."""
import pytest
from .planning import ProductionPlanningLane
from infra.gpu import planning_lane

def row():return {'id':'synthetic-parent','workspace_id':'workspace','operator_id':'operator','config_sha256':'a'*64,'config':{'agent_capability_id':'text-qwen35-9b'}}

def test_consumed_cycle_uses_only_completed_original_calls(monkeypatch):
 lane=ProductionPlanningLane(row());monkeypatch.setattr(lane,'guard',lambda:True)
 def consumed(*args,**kwargs):raise ValueError('PLANNING_CYCLE_ALREADY_RELEASED')
 monkeypatch.setattr(planning_lane,'acquire_owned_planning_lane',consumed)
 monkeypatch.setattr(lane,'_completed',lambda cycle:cycle=='prepare')
 lane.acquire('prepare');assert lane.record is None
 with pytest.raises(ValueError):lane.acquire('verify')

def test_uncertain_cycle_never_turns_into_completed_model_replay(monkeypatch):
 lane=ProductionPlanningLane(row());monkeypatch.setattr(lane,'guard',lambda:True)
 monkeypatch.setattr(lane,'_completed',lambda cycle:True)
 def uncertain(*args,**kwargs):raise ValueError('PLANNING_ORIGINAL_UNCERTAIN')
 monkeypatch.setattr(planning_lane,'acquire_owned_planning_lane',uncertain)
 with pytest.raises(ValueError,match='ORIGINAL_UNCERTAIN'):lane.acquire('prepare')

def test_active_cycle_retains_exact_original_receipt(monkeypatch):
 lane=ProductionPlanningLane(row());original={'receipt':'synthetic-original'}
 monkeypatch.setattr(planning_lane,'acquire_owned_planning_lane',lambda *args,**kwargs:original)
 lane.acquire('prepare');assert lane.record is original
