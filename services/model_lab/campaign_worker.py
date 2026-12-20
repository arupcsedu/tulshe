"""Once-only scientific coordinator; importing performs no admission or CUDA."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import os
import threading
import time

from fastapi import HTTPException
from services.api import model_lab_campaigns as campaign
from services.api.db import digest,transaction,uid
from . import campaign_native,campaign_pairs
from .campaign_agents import Orchestrator


def _guard(run):
    with transaction()as conn:campaign.authority(conn,run)
    return True


def _cleanup_guard(run):
    with transaction()as conn:
        current=conn.execute('SELECT config_sha256,lease_token FROM model_lab_campaign_runs WHERE id=%s',(run['id'],)).fetchone()
        if not current or current['config_sha256']!=run['config_sha256']or current['lease_token']!=run['lease_token']:
            raise ValueError('CAMPAIGN_CLEANUP_CUSTODY_CHANGED')
    return True


def _jobs(run):
    with transaction()as conn:
        return conn.execute("SELECT j.id,j.state,j.payload->>'capability_id' AS capability_id,c.run_id AS parent_id FROM model_lab_campaign_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.run_id=%s ORDER BY j.id",(run['id'],)).fetchall()


class PlanningLane:
    def __init__(self,run):self.run=run;self.record=None
    def acquire(self,cycle):
        if self.run['config']['agent_capability_id']!='text-qwen35-9b':
            raise ValueError('CAMPAIGN_OWNED_PLANNING_LANE_UNAVAILABLE')
        from infra.gpu.planning_lane import acquire_owned_planning_lane
        owner={'kind':'model_lab_campaign','id':self.run['id'],'config_sha256':self.run['config_sha256'],
               'capability_id':self.run['config']['agent_capability_id'],'cycle':cycle}
        self.record=acquire_owned_planning_lane(owner,guard=lambda:_guard(self.run))
    def release(self,*,cleanup=False):
        if self.record is None:return
        from infra.gpu.planning_lane import release_owned_planning_lane
        release_owned_planning_lane(self.record,guard=lambda:_cleanup_guard(self.run)if cleanup else _guard(self.run),
                                   agent_jobs=lambda:_jobs(self.run))
        self.record=None
    def cleanup(self):
        if self.record is None:return
        with transaction()as conn:
            conn.execute("UPDATE jobs SET cancel_requested=true WHERE id IN(SELECT job_id FROM model_lab_campaign_agent_calls WHERE run_id=%s)AND state NOT IN('completed','failed','partial','cancelled')",(self.run['id'],))
        deadline=time.monotonic()+90
        while any(row['state']not in{'completed','failed','partial','cancelled'}for row in _jobs(self.run)):
            if time.monotonic()>=deadline:raise ValueError('CAMPAIGN_PLANNING_CLEANUP_PENDING')
            time.sleep(.5)
        self.release(cleanup=True)


@contextmanager
def lease(run):
    stopped=threading.Event();errors=[]
    def beat():
        while not stopped.wait(15):
            try:campaign.heartbeat(run)
            except BaseException as error:errors.append(error);return
    thread=threading.Thread(target=beat,name='campaign-lease',daemon=True);thread.start()
    def guard():
        if errors:raise errors[0]
        return _guard(run)
    try:yield guard
    finally:stopped.set();thread.join(timeout=5)


def execute(run,*,native=None,pairs=None,orchestrator=None,lane=None):
    from services.api import model_lab_coordinator_timing as coordinator_timing
    coordinator_ticket=None
    native=native or campaign_native.execute;pairs=pairs or campaign_pairs.execute_schedule
    orchestrator=orchestrator or Orchestrator;lane=lane or PlanningLane(run)
    with lease(run)as guard:
        try:
            with transaction()as conn:
                attempts=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s ORDER BY ordinal',(run['id'],)).fetchall()
            for original in attempts:
                guard()
                if original['status']=='completed':continue
                if original['status']!='pending':raise ValueError('CAMPAIGN_ORIGINAL_ATTEMPT_STATUS_ONLY')
                with transaction()as conn:original=campaign.effective_attempt(conn,run,original)
                try:coordinator_ticket=coordinator_timing.begin_comparison(run,original)
                except Exception:coordinator_ticket=None # Original core recovery/admission stays authoritative.
                lane.acquire(original['comparison_id']+'-prepare')
                def fixed_execution():
                    # All actual planning jobs completed before the serial native
                    # lane. It never evicts a peer or resumes paused research.
                    lane.release()
                    if original['config'].get('native_config')is not None:
                        admitted=campaign.reserve_native(run,original)
                        receipt=native(run,admitted,guard)
                        campaign.record_native_result(run,admitted,receipt)
                    else:admitted=original;receipt={'training_executed':False}
                    if run['config'].get('operation')=='final_heldout':
                        from services.api.model_lab_campaign_final import open_heldout
                        open_heldout(run,guard)
                    outputs=pairs(run,admitted,guard)
                    safety_outputs=None
                    if run['config'].get('operation')=='final_heldout':
                        from .campaign_safety import execute as execute_safety
                        safety_outputs=execute_safety(run,guard)
                    lane.acquire(original['comparison_id']+'-verify')
                    return {'schema_version':'ltx-campaign-executed-comparison-v1',
                            'native_receipt':receipt,'inference_receipt':outputs,'safety_receipt':safety_outputs,'quality_qualified':False,'release_qualified':False}
                result=orchestrator(run,original,guard).execute(fixed_execution)
                lane.release()
                with transaction()as conn:
                    campaign.authority(conn,run)
                    # Generated media and model verdicts do not establish a
                    # measured technique outcome. A typed evaluator registrar
                    # resolves the actual immutable outputs and human records.
                    conn.execute("UPDATE model_lab_campaign_attempts SET status='awaiting_evaluation',updated_at=now()WHERE id=%s AND status IN('pending','awaiting_evaluation')",(original['id'],))
                    campaign._event(conn,run,'evaluation_verifier','canonical_outputs_awaiting_measurement',
                        {'comparison_id':original['comparison_id'],'receipt_digest':digest(result),
                         'model_verdict_does_not_qualify':True},original)
                try:coordinator_timing.finish(coordinator_ticket)
                except Exception:pass # Independent typed scoring/human waits are outside this execution interval.
                coordinator_ticket=None
            # Keep no delegated worker authority while awaiting independently
            # authenticated measurements; subsequent work is status-only.
            with transaction()as conn:
                waiting=conn.execute("SELECT 1 FROM model_lab_campaign_attempts WHERE run_id=%s AND status<>'completed'LIMIT 1",(run['id'],)).fetchone()
            campaign.finish(run,'blocked'if waiting else'completed',error_code='CAMPAIGN_TYPED_EVALUATION_REQUIRED'if waiting else None)
        except BaseException as error:
            cleanup_error=None
            try:lane.cleanup()
            except BaseException as failure:cleanup_error=failure
            try:coordinator_timing.incomplete(coordinator_ticket)
            except Exception:pass
            code=getattr(error,'code',None)or str(error)
            if not isinstance(code,str)or len(code)>100 or not code.replace('_','').isalnum():code='CAMPAIGN_EXECUTION_FAILED'
            campaign.finish(run,'uncertain'if cleanup_error or getattr(error,'native_terminal',True)is False else'blocked'if code in{'CAMPAIGN_VALIDATION_SELECTION_REQUIRED','CAMPAIGN_TYPED_EVALUATION_REQUIRED'}else'failed',error_code=code)
            raise


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--worker-id',default=uid('campaignworker'))
    parser.add_argument('--once',action='store_true');args=parser.parse_args(argv)
    while True:
        run=campaign.claim(args.worker_id)
        if run:execute(run)
        if args.once:return 0
        if not run:time.sleep(1)

if __name__=='__main__':raise SystemExit(main())
