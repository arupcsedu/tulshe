"""Actual protocol shape and parallel scheduling with explicit CPU stubs."""
from copy import deepcopy
import json
import threading
from . import campaign_agents as agents
from services.api.db import digest


def test_nested_real_worker_receipts_are_summarized_with_actual_provenance():
 native={'schema_version':'ltx-campaign-native-v1-host','native_action_id':'original-native','state':'completed',
  'receipt_sha256':'a'*64,'result_sha256':'b'*64,'elapsed_seconds':12.,'output_bytes':100,
  'execution':{'updates':2,'new_updates':2,'peak_vram_bytes':1234,'all_finite':True,'grad_norms':[.1,.2]},
  'receipt_path':'/private/no-browser-path'}
 children=[{'id':'job-base','native_process_drained':True,'prior_profile_restored':True,'output_size_bytes':1024,'output_sha256':'c'*64},
  {'id':'job-candidate','native_process_drained':True,'prior_profile_restored':True,'output_size_bytes':2048,'output_sha256':'d'*64}]
 inference={'schema_version':'ltx-campaign-inference-schedule-v1','matched_pairs':1,'canonical_parents':[{'id':'real-parent'}],
  'canonical_children':children,'failed_cases_retained':0}
 wrapper={'schema_version':'ltx-campaign-executed-comparison-v1','native_receipt':native,'inference_receipt':inference}
 result=agents.receipt_summary(wrapper)
 assert result['native']['native_action_id']=='original-native'and result['native']['receipt_sha256']=='a'*64
 assert result['native']['execution']['new_updates']==2 and result['inference']['actual_output_bytes']==3072
 assert result['inference']['canonical_child_receipts_sha256']==digest(children)
 assert result['inference']['all_native_children_drained']is True
 assert '/private/'not in json.dumps(result)and 'grad_norms'not in json.dumps(result)
 damaged=deepcopy(wrapper);damaged['inference_receipt']['canonical_children'][0]['output_sha256']='f'*64
 assert agents.receipt_summary(damaged)['full_evidence_sha256']!=result['full_evidence_sha256']


def test_large_cohort_packet_preserves_digest_without_embedding_schedule():
 schedule=[{'sample_id':f'scene-{index}','seed':42,'variant':variant,'settings_digest':'a'*64}for index in range(200)for variant in('baseline','candidate')]
 value={'id':'S02','techniques':['T2'],'recipe_digest':'b'*64,'native_config':{'config_digest':'c'*64,'steps':20,'recipe':{'training_seed':43}},'inference_schedule':schedule,'selected_from_validation':None}
 summary=agents.comparison_summary({'config':value,'config_sha256':digest(value)})
 assert summary['native_seed']==43 and summary['inference_requests']==400
 assert summary['inference_schedule_digest']==digest(schedule)and len(json.dumps(summary))<2000


def test_each_developer_and_verifier_wave_starts_all_three_before_waiting():
 barrier=threading.Barrier(3);calls=[];lock=threading.Lock()
 class Client:
  def call(self,role,slot,round,packet):
   if role!='master':barrier.wait(timeout=2)
   with lock:calls.append((role,slot,round))
   return {'role':role,'summary':'Synthetic CPU protocol decision.','verdict':'accept','feedback':[],
    'next_task':'execute'if role=='master'and ':execute:'in slot else'complete','canonical_job_id':'synthetic-'+role,'decision_sha256':'d'*64}
 config={'id':'S02','techniques':['T2'],'recipe_digest':'a'*64,'native_config':None,'inference_schedule':[], 'selected_from_validation':None}
 run={'id':'run','campaign_id':'campaign','config':{'matrix_digest':'b'*64}}
 attempt={'id':'attempt','config':config,'config_sha256':digest(config)};native=[]
 result=agents.Orchestrator(run,attempt,lambda:True,client=Client()).execute(lambda:native.append('once')or{'schema_version':'synthetic-cpu-only'})
 assert len(calls)==9 and {row[0]for row in calls}==set(agents.DEVELOPERS+agents.VERIFIERS+('master',))
 assert native==['once']and result['schema_version']=='synthetic-cpu-only'
