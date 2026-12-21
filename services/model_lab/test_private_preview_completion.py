"""Independent full-path CPU controls; all jobs/media are explicit fixtures.

Real projections, phase JSON consumption, canonical public-job rendering,
task receipt validation and parent completion run against in-memory SQL seams.
No model, database, GPU, runtime configuration or genuine qualification is used.
"""
from contextlib import contextmanager
from copy import deepcopy
import json

import httpx
import pytest

from services.api import model_lab as lab,model_lab_metrics as metrics
from services.api.db import digest
from services.api.test_model_lab_private_video_preview_controls import preview_binding,decision_metadata
from . import agent_jobs,preview_decisions as protocol,production_orchestrator as flow
from .test_private_preview_roles import preview_row,Lane
from .test_preview_decisions import published_row

HTTP_CLIENT=httpx.Client
ASYNC_HTTP_CLIENT=httpx.AsyncClient


class Result:
    def __init__(self,rows=()):self.rows=list(rows)
    def fetchone(self):return deepcopy(self.rows[0])if self.rows else None
    def fetchall(self):return deepcopy(self.rows)


class OriginalChildren:
    """Two original canonical-shaped receipts; never generated media."""
    def __init__(self,*,missing_asset=False):
        self.created=[];self.missing_asset=missing_asset;self.snapshots=[]
    def create_children(self,conn,row):
        if len(self.created)<2:self.created.append(('baseline','candidate')[len(self.created)])
    def public(self):
        jobs={variant:{'id':'job_'+digest({'synthetic_video_variant':variant})[:32],
            'state':'completed','asset_id':'asset_'+digest({'synthetic_asset_variant':variant})[:32],
            'output_sha256':digest({'synthetic_video_bytes':variant}),
            'charge_state':'charged','charged_credits':225,'released_credits':0}
            for variant in self.created}
        if self.missing_asset and 'candidate'in jobs:jobs['candidate'].pop('asset_id')
        completed=set(jobs)=={'baseline','candidate'}
        return {'state':'completed'if completed else'pending','jobs':jobs,
            'evidence':{'paired_native_completed':completed,'quality_qualified':False,'release_qualified':False}}
    def observe(self,conn,row):
        value=self.public();self.snapshots.append(deepcopy(value));return value
    def cancel_for_experiment(self,*args):pytest.fail('Completed original fixture media cannot be replaced or cancelled')


def use_duration(row,duration):
    """Rebuild only this test's original accepted scope through real controls."""
    from services.api import model_lab_private_video_preview as preview
    cfg=row['config'];pair=cfg['production'];request=deepcopy(cfg['request'])
    request.pop('request_body_digest');request['duration_seconds']=duration
    pair['parameters']=preview.spec.settings('video-ltx25',pair['prompt'],{
        'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':42})
    pair['settings'].update(parameters=deepcopy(pair['parameters']),native_frames=24*duration+1,output_frames=24*duration)
    pair['settings_digest']=digest(pair['settings'])
    pair['command_digests']=preview.command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'])
    pair['preview_scope']['duration_seconds']=duration
    pair['pair_digest']=digest({'schema_version':'ltx-private-video-preview-pair-v1',
        'source_identity':cfg['private_video_preview']['source_pair_identity_sha256'],'scope':pair['preview_scope'],
        'parameters':pair['parameters'],'settings_digest':pair['settings_digest'],'command_digests':pair['command_digests']})
    cfg['request']={**request,'request_body_digest':digest(request)}
    cfg.update(baseline_version_id=lab.BASE_VERSION,evaluation={
        'samples':[{'id':'production-pair-seed-42','source_sample_id':'production-pair',
                    'seed':42,'prompt_digest':pair['prompt_digest']}],
        'settings_digest':pair['settings_digest'],'cohort_digest':digest({'synthetic_cohort':pair['pair_digest']})})
    # Real metadata validators consume only decision_metadata's disposable
    # synthetic facts; no profile is installed or genuinely qualified here.
    cfg[preview.DECISION_FIELD]=preview.decision_profiles()
    row.update(config_sha256=digest(cfg),cancel_requested=False,status='running')
    preview.validate_pair(row,pair)


@pytest.mark.parametrize('duration',[20,30])
@pytest.mark.parametrize('outcome',['complete','verifier_veto','master_veto','failed_deterministic_check'])
def test_all_nine_actual_client_results_reach_the_correct_parent_terminal_gate(
        preview_row,decision_metadata,monkeypatch,duration,outcome):
    from services.workers import fixed_json,text_registry
    row=preview_row;use_duration(row,duration);original_config=deepcopy(row['config'])
    jobs={};slots={};tasks={};events=[];terminal=[];tokenizer_requests=[]
    children=OriginalChildren(missing_asset=outcome=='failed_deterministic_check')
    # Keep Client.preflight_packet AND TextClient's full preflight/normalizer.
    # Only exact tokenizer HTTP and process-owned metadata/credential seams are
    # synthetic. The IDs/count below are not a real model token measurement.
    cfg=decision_metadata['cfg']
    cfg.update(base_url='http://127.0.0.1:18000',tokenizer_base_url='http://127.0.0.1:18002')
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-private-preview-token-'*3)
    def tokenizer(request):
        assert request.url.path=='/tokenize/fixed-json'
        body=json.loads(request.content)
        messages,profile,request_sha=fixed_json.validate_tokenizer_request(body['request'],cfg,body['output_profile'])
        assert len(messages)==2 and messages[0]['role']=='system'and messages[1]['role']=='user'
        assert body['request']['max_tokens']==512
        tokenizer_requests.append({'request':deepcopy(body['request']),'request_sha256':request_sha,
            'profile':deepcopy(profile),'admitted_agents':len(slots),'media_variants':list(children.created)})
        return httpx.Response(200,json={'tokens':list(range(7000)),'count':7000,
            'max_model_len':cfg.get('context_window',10000),'request_sha256':request_sha,'output_profile':profile})
    def forbidden_engine(request):pytest.fail('No native model HTTP is permitted: '+str(request.url))
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:HTTP_CLIENT(**kwargs,transport=httpx.MockTransport(tokenizer)))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:ASYNC_HTTP_CLIENT(**kwargs,transport=httpx.MockTransport(forbidden_engine)))

    class Connection:
        def execute(self,statement,args=()):
            if statement.startswith('SELECT * FROM operations_controls'):return Result()
            if statement.startswith('SELECT sequence,data FROM ('):return Result()
            if statement.startswith('UPDATE jobs SET cancel_requested=true'):
                assert jobs[args[0]]['state']=='completed';return Result()
            if statement.startswith('SELECT 1 FROM model_lab_agent_calls'):
                experiment,role,round,job_id,workspace,user=args
                job=jobs[job_id];call=slots[job_id]
                assert (experiment,workspace,user)==(row['id'],row['workspace_id'],row['operator_id'])
                assert call['role']==role and call['round']==round and job['state']=='completed'
                return Result([{'original_completed_job':True}])
            if statement.startswith('UPDATE model_lab_tasks SET status='):
                status,summary,evidence,experiment,role=args
                assert experiment==row['id'];tasks[role]={'status':status,'summary':summary,'evidence':deepcopy(evidence.obj)}
                return Result()
            if statement.startswith('SELECT 1 FROM model_lab_native_actions'):return Result()
            if statement.startswith('SELECT 1 FROM model_lab_tasks'):
                return Result([{'unfinished_role':role}for role in lab.ROLE_IDS if tasks.get(role,{}).get('status')!='completed'])
            if statement.startswith('UPDATE model_lab_experiments SET status='):
                status,error,experiment=args;assert experiment==row['id'];terminal.append((status,error));return Result()
            pytest.fail('Unexpected in-memory control SQL: '+statement)
    connection=Connection()
    @contextmanager
    def transaction():yield connection
    monkeypatch.setattr(agent_jobs,'transaction',transaction)
    monkeypatch.setattr(flow,'transaction',transaction)
    monkeypatch.setattr(lab,'transaction',transaction)
    monkeypatch.setattr(lab,'authority',lambda *a,**k:row)
    monkeypatch.setattr(lab,'event',lambda *a,**k:events.append((a,k)))
    monkeypatch.setattr(lab,'decide',lambda *a,**k:events.append((a,k)))
    monkeypatch.setattr(lab,'cancel_child_jobs',lambda *a:None)
    monkeypatch.setattr(flow.media,'observe',lambda *a:children.public())
    monkeypatch.setattr(flow.media,'public_children',lambda *a:children.public())
    monkeypatch.setattr(agent_jobs.jobs,'get_job',lambda conn,workspace,ident:deepcopy(jobs[ident]))
    from services.api import model_lab_phase_timing as timing
    monkeypatch.delenv('TULSHE_MODEL_LAB_PHASE_PROFILE',raising=False)
    monkeypatch.setattr(timing,'before_media_admission',lambda *a,**k:None)
    monkeypatch.setattr(timing,'begin_media',lambda *a:None)
    monkeypatch.setattr(timing,'finish_media',lambda *a:None)
    for name in ['reserve_native','native_state','register_candidate','record_measurements']:
        monkeypatch.setattr(lab,name,lambda *a,_name=name,**k:pytest.fail('Unexpected training/scoring call: '+_name))

    client=agent_jobs.Client(row,lambda:None)
    def original_admission(role,slot,round,packet):
        assert slot not in {call['slot']for call in slots.values()},'No repeated model inference is permitted'
        body=client._body(role,packet,slot=slot)
        action=protocol.expected_action(role,slot);verdict='accept'
        if outcome=='verifier_veto'and role=='evaluation_verifier':verdict='block'
        if outcome=='master_veto'and slot=='master-final':verdict='revise'
        value={'role':role,'summary':'Synthetic original '+slot+' receipt; no model was called.',
            'verdict':verdict,'feedback':[],'next_task':action if verdict=='accept'else verdict}
        expected_id=protocol.preset(action)['preset_id']
        assert body['parameters']=={'max_output_tokens':512,'output_preset':expected_id}
        assert len(body['input']['prompt'].encode())<=flow.MAX_AGENT_PROMPT_BYTES
        ident='job_'+digest({'synthetic_original_slot':slot})[:32]
        job=published_row(value,expected_id);job.update(id=ident,user_id=row['operator_id'],workspace_id=row['workspace_id'])
        accepted_profile=fixed_json.native_output_profile(cfg,preset_id=expected_id)
        job['payload']['output_profile']=deepcopy(accepted_profile)
        job['result']['structured_output']['output_profile']=deepcopy(accepted_profile)
        jobs[ident]=job;slots[ident]={'slot':slot,'role':role,'round':round,'packet':deepcopy(packet)}
        return ident
    monkeypatch.setattr(client,'_admit',original_admission)
    lane=Lane()
    flow.ProductionOrchestrator(row,lambda:None,client=client,children=children,pause=lambda _:None,lane=lane).run()

    assert len(slots)==9 and {call['slot']for call in slots.values()}=={slot for _,slot in flow.AGENT_SLOTS}
    assert len(tokenizer_requests)==13
    assert all(call['admitted_agents']==0 and call['media_variants']==[]for call in tokenizer_requests[:9])
    assert all(call['admitted_agents']==5 and call['media_variants']==[]for call in tokenizer_requests[9:])
    budgets=[args[4]for args,kwargs in events if len(args)>=5 and args[3]=='projection_budget_checked']
    assert len(budgets)==2
    assert [len(receipt['tokenizer_checks'])for receipt in budgets]==[9,4]
    for receipt in budgets:
        assert receipt['generation_requests']==0 and receipt['prospective_shapes_only']is True
        assert receipt['digest']==digest({key:value for key,value in receipt.items()if key!='digest'})
        assert all(item['input_tokens']==7000 and item['output_tokens']==512 for item in receipt['tokenizer_checks'].values())
        for slot,proof in receipt['tokenizer_checks'].items():
            matches=[call for call in tokenizer_requests if call['request_sha256']==proof['request_sha256']]
            assert matches and proof['output_profile_sha256']==fixed_json.digest(matches[0]['profile'])
    assert children.created==['baseline','candidate']and row['config']==original_config
    assert set(tasks)==lab.ROLE_IDS and all(task['status']=='completed'for task in tasks.values())
    for role,task in tasks.items():
        assert task['evidence']['canonical_job_id']in jobs
        if role in flow.VERIFIERS:
            receipt=task['evidence']['executed_tests']
            assert receipt['digest']==digest({key:value for key,value in receipt.items()if key!='digest'})
            assert receipt['passed']==all(receipt['checks'].values())
    expected_terminal=[('completed',None)]if outcome=='complete'else[
        ('blocked','MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED')]
    assert terminal==expected_terminal
    assert lane.events==[('acquire','prepare'),('release',None),('acquire','verify'),('cleanup',None)]
    # Delivery and agent acceptance never manufacture quality/cost/science data.
    summaries=metrics.aggregate(row['config'],[],None)
    assert all(metric['status']=='unavailable'and metric['value']is None and metric['qualified']is False for metric in summaries)
    assert all(row['config']['policy'][key]is False for key in ['production_eligible','quality_qualified','release_qualified'])
