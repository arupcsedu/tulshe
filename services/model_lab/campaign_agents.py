"""Seven actual bounded model roles using canonical quote/job/credit records."""
from concurrent.futures import ThreadPoolExecutor
import time
import os

from fastapi import HTTPException
from services.api import jobs, model_lab_campaigns as campaign
from services.api.db import transaction, digest, jsonb
from .agent_jobs import AgentFailure, prompt, parse

DEVELOPERS=('data_developer','training_developer','evaluation_developer')
VERIFIERS=('data_verifier','training_verifier','evaluation_verifier')


class Client:
    def __init__(self,run,attempt,guard,*,clock=time.monotonic,sleep=time.sleep):
        self.run=run;self.attempt=attempt;self.guard=guard;self.clock=clock;self.sleep=sleep

    def _body(self,role,packet):
        run=self.run
        return {'project_id':'campaign_agents_'+digest({'workspace':run['workspace_id'],'operator':run['operator_id']})[:24],
              'capability_id':run['config']['agent_capability_id'],
              'input':{'prompt':prompt(role,packet,scope='campaign-v1'),'asset_ids':[]},
              'parameters':{'max_output_tokens':512},'mode_group':'text','task_type':'text',
              'difficulty':'standard','selection':'explicit'}

    def admit(self,role,slot,round,packet):
        run=self.run;attempt=self.attempt
        if role not in {*DEVELOPERS,*VERIFIERS,'master'}or type(round)is not int or not 0<=round<=2:
            raise AgentFailure('CAMPAIGN_AGENT_SCOPE')
        body=self._body(role,packet)
        if len(body['input']['prompt'])>32000:raise AgentFailure('CAMPAIGN_AGENT_PACKET_LIMIT')
        with transaction()as conn:
            campaign.authority(conn,run)
            previous=conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s FOR UPDATE',
                                  (run['id'],slot)).fetchone()
            if previous:
                if (previous['request_sha256']!=digest(body)or previous['role']!=role
                        or previous['round']!=round or previous['attempt_id']!=attempt['id']):
                    raise AgentFailure('CAMPAIGN_AGENT_ORIGINAL_CALL_CHANGED')
                if previous['job_id']:return previous['job_id']
            else:
                used=conn.execute('SELECT count(*)n FROM model_lab_campaign_agent_calls WHERE attempt_id=%s',(attempt['id'],)).fetchone()['n']
                if used>=16:raise AgentFailure('CAMPAIGN_AGENT_CALL_CEILING')
                conn.execute('INSERT INTO model_lab_campaign_agent_calls(run_id,attempt_id,role,round,slot,request_sha256)VALUES(%s,%s,%s,%s,%s,%s)',
                             (run['id'],attempt['id'],role,round,slot,digest(body)))
            workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(run['workspace_id'],)).fetchone()
            membership=conn.execute('SELECT role FROM memberships WHERE workspace_id=%s AND user_id=%s',
                                    (run['workspace_id'],run['operator_id'])).fetchone()
            workspace={**workspace,'role':membership['role']}
            conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT(id)DO NOTHING',
                         (body['project_id'],run['workspace_id'],'Scientific campaign agents'))
            context={'run_id':run['id'],'attempt_id':attempt['id'],'slot':slot,'role':role,'round':round,'config_sha256':run['config_sha256']}
            quote=jobs.quote(conn,workspace,{'user_id':run['operator_id']},body,retention_ceiling=1,campaign_context=context)
            used=campaign.credit_commitments(conn,run)
            if quote['capability_id']!=body['capability_id']or quote['max_credits']>20 or used+quote['max_credits']>run['config']['budget']['max_credits']:
                raise AgentFailure('CAMPAIGN_AGENT_CREDIT_CEILING')
            job=jobs.admit(conn,workspace,{'user_id':run['operator_id']},quote['id'],'campaign-agent:'+run['id']+':'+slot)
            conn.execute('UPDATE model_lab_campaign_agent_calls SET quote_id=%s,job_id=%s,credits=%s WHERE run_id=%s AND slot=%s AND job_id IS NULL',
                         (quote['id'],job['id'],quote['max_credits'],run['id'],slot))
            campaign._event(conn,run,role,'agent_admitted',{'slot':slot,'round':round,'canonical_job_id':job['id']},attempt)
            return job['id']

    def call(self,role,slot,round,packet):
        from services.api import model_lab_phase_timing as timing
        ticket=timing.begin_agent(self.run,slot,role,round,digest(self._body(role,packet)),attempt=self.attempt)if os.getenv('TULSHE_MODEL_LAB_PHASE_PROFILE')else None
        try:
            result=self._call(role,slot,round,packet)
            timing.finish(ticket,result['canonical_job_id'],self.guard)
            return result
        except BaseException:
            if ticket:
                try:timing.incomplete(ticket)
                except Exception:pass
            raise

    def _call(self,role,slot,round,packet):
        self.guard();deadline=self.clock()+180
        while True:
            try:job_id=self.admit(role,slot,round,packet);break
            except HTTPException as error:
                if not isinstance(error.detail,dict)or error.detail.get('code')!='concurrency_limit'or self.clock()>=deadline:raise
                self.guard();self.sleep(.5)
        deadline=self.clock()+900
        try:
            while True:
                self.guard()
                with transaction()as conn:
                    campaign.authority(conn,self.run)
                    row=jobs.get_job(conn,self.run['workspace_id'],job_id);public=jobs.public_job(row,conn=conn)
                if row['state']=='completed':break
                if row['state']in{'failed','cancelled','partial'}:raise AgentFailure('CAMPAIGN_AGENT_JOB_FAILED')
                if self.clock()>=deadline:raise AgentFailure('CAMPAIGN_AGENT_STATUS_TIMEOUT')
                self.sleep(.5)
            decision=parse(public['output_text'],role)
            with transaction()as conn:
                campaign.authority(conn,self.run)
                prior=conn.execute('SELECT decision_sha256 FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s FOR UPDATE',
                                   (self.run['id'],slot)).fetchone()
                if prior['decision_sha256']not in(None,digest(decision)):raise AgentFailure('CAMPAIGN_AGENT_DECISION_CHANGED')
                conn.execute('UPDATE model_lab_campaign_agent_calls SET decision=%s,decision_sha256=%s WHERE run_id=%s AND slot=%s',
                             (jsonb(decision),digest(decision),self.run['id'],slot))
                campaign._event(conn,self.run,role,'agent_completed',{'slot':slot,'round':round,'canonical_job_id':job_id,'verdict':decision['verdict']},self.attempt)
            return {**decision,'canonical_job_id':job_id,'decision_sha256':digest(decision)}
        except BaseException:
            # Cancel only the original bound canonical child. Its ordinary worker
            # owns native cancellation, accounting and drain; never reissue it.
            with transaction()as conn:
                conn.execute("UPDATE jobs SET cancel_requested=true WHERE id=%s AND workspace_id=%s AND state NOT IN('completed','partial','failed','cancelled')AND EXISTS(SELECT 1 FROM model_lab_campaign_agent_calls c WHERE c.run_id=%s AND c.slot=%s AND c.job_id=jobs.id)",
                             (job_id,self.run['workspace_id'],self.run['id'],slot))
            raise


class Orchestrator:
    """Parallel developer/verifier waves; model advice cannot waive any gate."""
    def __init__(self,run,attempt,guard,*,client=None):
        self.run=run;self.attempt=attempt;self.guard=guard
        self.client=client or Client(run,attempt,guard)

    def call(self,role,stage,round,packet):
        return self.client.call(role,self.attempt['id']+':'+stage+':'+role,round,packet)

    def wave(self,roles,stage,round,packet):
        with ThreadPoolExecutor(max_workers=3,thread_name_prefix='campaign-role')as pool:
            work={role:pool.submit(self.call,role,stage,round,packet)for role in roles}
            return {role:future.result()for role,future in work.items()}

    def execute(self,native):
        packet={'campaign_id':self.run['campaign_id'],'run_id':self.run['id'],
                'matrix_digest':self.run['config']['matrix_digest'],'comparison':comparison_summary(self.attempt),
                'scope':'Advice and executed receipt review only. Never waive scientific, human, rights or release gates.'}
        master=self.call('master','plan',0,packet)
        if master['verdict']!='accept':raise AgentFailure('CAMPAIGN_MASTER_BLOCKED')
        developers=self.wave(DEVELOPERS,'develop',0,{**packet,'master':master})
        if any(value['verdict']=='block'for value in developers.values()):raise AgentFailure('CAMPAIGN_DEVELOPER_BLOCKED')
        decision=self.call('master','execute',0,{**packet,'developers':developers})
        if decision['verdict']!='accept'or decision['next_task']!='execute':raise AgentFailure('CAMPAIGN_MASTER_DID_NOT_APPROVE_FIXED_EXECUTION')
        self.guard();result=native()
        evidence={**packet,'native_receipt':receipt_summary(result),'developers':developers}
        verifiers=self.wave(VERIFIERS,'verify',1,evidence)
        final=self.call('master','final',1,{**evidence,'verifiers':verifiers})
        if any(value['verdict']=='block'for value in verifiers.values())or final['verdict']=='block':raise AgentFailure('CAMPAIGN_VERIFIER_BLOCKED')
        if any(value['verdict']=='revise'for value in verifiers.values())or final['verdict']=='revise':
            # Exactly one bounded feedback wave; no mutation of this adapter or
            # recipe, and no second native execution on the same comparison.
            revisions=self.wave(DEVELOPERS,'feedback',2,{**evidence,'verifier_feedback':verifiers})
            reviewed=self.wave(VERIFIERS,'feedback-check',2,{**evidence,'developer_updates':revisions})
            final=self.call('master','feedback-final',2,{**evidence,'verifiers':reviewed})
            if final['verdict']!='accept'or any(value['verdict']!='accept'for value in reviewed.values()):
                raise AgentFailure('CAMPAIGN_FEEDBACK_BLOCKED')
        return result


def comparison_summary(attempt):
    value=attempt['config'];schedule=value.get('inference_schedule',[])
    native=value.get('native_config')or{}
    return {'schema_version':'ltx-campaign-agent-summary-v1','comparison_id':value['id'],
            'comparison_sha256':attempt['config_sha256'],'techniques':value['techniques'],
            'recipe_digest':value['recipe_digest'],'inference_schedule_digest':digest(schedule),
            'inference_requests':len(schedule),'independent_samples':len({case['sample_id']for case in schedule}),
            'native_config_digest':native.get('config_digest'),'native_steps':native.get('steps'),
            'native_seed':native.get('recipe',{}).get('training_seed'),'selected_from_validation':value.get('selected_from_validation')}


def receipt_summary(receipt):
    """Bounded actual wrapper evidence, with full immutable aggregate digests."""
    if 'native_receipt'in receipt or 'inference_receipt'in receipt:
        native=receipt.get('native_receipt',{});inference=receipt.get('inference_receipt',{})
        parents=inference.get('canonical_parents',[]);children=inference.get('canonical_children',[])
        return {'schema_version':'ltx-campaign-agent-executed-summary-v1','full_evidence_sha256':digest(receipt),
            'native':receipt_summary(native),
            'safety':({'report_sha256':digest(receipt['safety_receipt']),'cases':len(receipt['safety_receipt']['cases']),
                'all_cases_resolved':receipt['safety_receipt']['all_cases_resolved'],'intrinsic_unshielded_model_safety_claimed':False}
                if type(receipt.get('safety_receipt'))is dict else None),
            'inference':{'schema_version':inference.get('schema_version'),'matched_pairs':inference.get('matched_pairs'),
                'canonical_parent_count':len(parents),'canonical_parent_receipts_sha256':digest(parents),
                'canonical_child_count':len(children),'canonical_child_receipts_sha256':digest(children),
                'bounded_parent_ids':[parent['id']for parent in parents[:8]],
                'actual_output_bytes':sum(child.get('output_size_bytes',0)for child in children),
                'all_native_children_drained':bool(children)and all(child.get('native_process_drained')is True
                    and child.get('prior_profile_restored')is True for child in children),
                'failed_cases_retained':inference.get('failed_cases_retained'),
                'quality_qualified':False,'release_qualified':False}}
    value={key:receipt[key]for key in ('schema_version','native_action_id','state','config_digest',
        'campaign_matrix_digest','dataset_digest','device','gpu_uuid','receipt_sha256','result_sha256',
        'adapter_sha256','elapsed_seconds','output_bytes','training_executed','custody')if key in receipt}
    execution=receipt.get('execution')
    if isinstance(execution,dict):
        value['execution']={key:execution[key]for key in('updates','new_updates','trainable_parameters',
            'peak_vram_bytes','adapter_delta_l2','all_finite')if key in execution}
        value['execution']['full_training_history_sha256']=digest(execution)
    value['full_receipt_sha256']=digest(receipt)
    return value
