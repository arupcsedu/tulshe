"""One opt-in real main web upscaled720 job using existing Alice credits.

No grants, fixture endpoints, inference retry, model download or service restart.
Observation and collection modes recover evidence without another generation.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,secrets,subprocess,sys,time
from datetime import datetime,timezone
from fractions import Fraction
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
CAPABILITY='video-kandinsky720';ROUTE='native-kandinsky-video-720'
RELEASE='kandinsky6-lite-sr-4c487e8b-3d667292-upscaled720-v1'
CHECKPOINT='df361605f4b647d7da14852c7e9e6e82f19aac9444d2d12846a16456c7795c91'
PRIVATE=ROOT/'.data/video720-main-canary';OUTPUT=ROOT/'artifacts/verification/video720/actual-web'
FILES=['tests/verification/video720/main_canary.py','tests/verification/video720/main_canary.spec.ts','tests/verification/video720/input.json',
 'apps/web/src/App.tsx','apps/web/src/composer.ts','apps/web/src/AssetViewer.tsx','services/api/catalog.py','services/api/jobs.py','services/api/worker.py','services/api/capacity.py','services/api/runtime_cleanup.py','services/api/cleanup.py',
 'services/asset_processing/client.py','services/asset_processing/worker.py','infra/gpu/video720_runtime.py']
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2,default=str)+'\n');path.chmod(0o600)
def runtime_environment():
 path=ROOT/'.data/runtime-env.json';env=json.loads(path.read_text())
 for key,value in env.items():
  if key.startswith('TULSHE_DECODE_') or key in {'TULSHE_PROFILE','TULSHE_VIDEO_720_RUNTIME_FILE'}:os.environ[key]=value
def inventory():
 from infra.gpu.video720_runtime import inventory as existing_inventory
 return existing_inventory()
def controls(conn):
 rows=conn.execute('SELECT scope,resource_id,paused,unsafe,reason_code,expires_at FROM operations_controls ORDER BY scope,resource_id').fetchall()
 return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
def preflight(image):
 from services.api import db
 from services.workers.media.native import video720 as native
 from services.asset_processing.client import configuration
 from infra.gpu import video720_runtime as runtime
 config,_=native.configuration()
 if config['runtime_image_digest']!=image or config['checkpoint_digest']!=CHECKPOINT:raise RuntimeError('Scheduled runtime pins differ from the private configured profile')
 if not native.status():raise RuntimeError('Exact native upscaled720 worker is not healthy')
 with db.transaction() as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  owners=conn.execute("SELECT m.user_id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id='workspace_alpha' AND m.role='owner' AND u.deleted_at IS NULL ORDER BY m.user_id").fetchall()
  if owners!=[{'user_id':'user_alice'}]:raise RuntimeError('Alpha must currently have exactly Alice as owner')
  if conn.execute("SELECT count(*) n FROM jobs WHERE payload->>'capability_id'=%s",(CAPABILITY,)).fetchone()['n']:raise RuntimeError('An original main video720 job already exists; observe/collect it without another generation')
  lots=conn.execute("SELECT id,source,origin,available,held,frozen,expires_at FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall()
  eligible=conn.execute("SELECT coalesce(sum(available),0) n FROM credit_lots WHERE workspace_id='workspace_alpha' AND frozen=false AND(expires_at IS NULL OR expires_at>now())").fetchone()['n']
  if eligible<225 or any(row['held'] for row in lots):raise RuntimeError('225 existing eligible credits and zero held credits are required; never fund automatically')
  control_sha=controls(conn)
 cell=runtime.inspect(runtime.NAME)
 if not cell or not cell['State']['Running'] or not runtime.attest(cell,image):raise RuntimeError('The exact scoped video720 cell is not attested running')
 return {'lots':lots,'eligible_credits':eligible,'controls_sha256':control_sha,'residents':inventory(),'decode_image_digest':configuration()['image_id'],
  'cell':{'container_id':cell['Id'],'image_digest':cell['Image'],'configuration_sha256':runtime.fingerprint(cell)},
  'runtime_image_digest':config['runtime_image_digest'],'adapter_digest':native.source_digest()}
def canonical(state,baseline,folder):
 import httpx
 from services.api import db
 from services.asset_processing.client import probe,configuration
 from services.workers.media.native import video720 as native
 from infra.gpu import video720_runtime as runtime
 fixture=json.loads((ROOT/'tests/verification/video720/input.json').read_text());path=folder/'download.mp4';asset=state['manifest']
 checks={'download_exists':path.is_file(),'download_sha256':path.is_file() and sha(path)==asset['sha256'],'browser_complete':state.get('browser_passed') is True,
  'one_browser_job_post':state.get('job_post_count')==1,'normal_speed_full_playback':state.get('full_normal_speed_playback') is True,'no_review_button':state.get('no_review_button') is True,
  'no_external_browser_requests':not state.get('unexpected_external_request'),'all11_resident_cells_unchanged':inventory()==baseline['residents']}
 if not checks['download_sha256']:raise ValueError('Canonical downloaded video bytes are missing or differ')
 metadata=native.validate_video(path,expected=asset)
 full=probe(path,count_frames=True,timeout=60,max_duration_seconds=6,max_width=1280,max_height=720,max_tracks=2,max_frame_rate=24,max_frames=121)
 videos=[s for s in full.get('streams',[]) if s.get('codec_type')=='video'];audios=[s for s in full.get('streams',[]) if s.get('codec_type')=='audio']
 checks['independent_confined_full_decode']=full.get('_sandbox',{}).get('full_decode') is True and full['_sandbox']['image_id']==baseline['decode_image_digest']==configuration()['image_id']
 checks['exact_decoded_video']=len(videos)==1 and (int(videos[0]['width']),int(videos[0]['height']),videos[0]['codec_name'],int(videos[0].get('nb_read_frames',0)))==(1280,720,'h264',121) and Fraction(videos[0]['avg_frame_rate'])==24
 checks['exact_decoded_audio']=len(audios)==1 and audios[0]['codec_name']=='aac' and int(audios[0]['sample_rate'])==44100 and audios[0]['channels']==2
 checks['no_extra_tracks']=len(full['streams'])==2
 checks['honest_upscaled_provenance']=asset.get('native_720_generation') is False and asset.get('input_training_included') is False and asset.get('num_inference_steps')==10 and asset.get('sr_steps_per_tile')==2 and asset.get('sr_tiles')==6 and asset.get('sr_evaluations')==12
 checks['actual_chain_and_audio_provenance']=asset.get('generation_chains')==1 and asset.get('base_transformer_evaluations')==10 and asset.get('sr_transformer_evaluations')==12 and asset.get('base_geometry')==[768,432] and asset.get('raw_sr_geometry')==[1536,864] and asset.get('final_geometry')==[1280,720] and bool(re.fullmatch('[a-f0-9]{64}',asset.get('source_audio_sha256',''))) and asset.get('cuda_synchronized_before_release') is True and asset.get('component_pins')==native.COMPONENT_PINS
 checks['bounded_torch_allocator']=0<asset.get('torch_peak_allocated_bytes',0)<=28*1024**3 and 0<asset.get('torch_peak_reserved_bytes',0)<=28*1024**3
 child=asset.get('child_execution',{});allocation=asset.get('allocator_configuration',{});observations=asset.get('observations',[])
 checks['single_child_reaped_and_drained']=child.get('reaped') is True and child.get('cuda_synchronized_before_exit') is True and child.get('forced') is False
 checks['effective_expandable_allocator']=allocation.get('backend')=='native' and allocation.get('cuda_graphs') is False and allocation.get('effective_settings',{}).get('expandable_segments') is True and asset.get('compiled_sr_blocks')==32
 checks['observed_minimum_device_headroom']=bool(observations) and all(item.get('device_free_bytes',0)>=2*1024**3 for item in observations)
 checks['exact_frame_stage_witnesses']=all(asset.get(key,{}).get('shape')==shape and bool(re.fullmatch('[a-f0-9]{64}',asset.get(key,{}).get('sha256',''))) for key,shape in [('base_frames',[121,432,768,3]),('raw_sr_frames',[121,864,1536,3]),('final_720_frames',[121,720,1280,3])])
 cell=runtime.inspect(runtime.NAME)
 checks['exact_scoped_runtime_unchanged']=bool(cell and cell['State']['Running'] and cell['Id']==baseline['cell']['container_id'] and runtime.attest(cell,state['expected_image']) and runtime.fingerprint(cell)==baseline['cell']['configuration_sha256'])
 safe_job=None
 with db.transaction() as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  job=conn.execute('SELECT id,user_id,workspace_id,project_id,state,charge_state,max_credits,charged_credits,released_credits,payload,result FROM jobs WHERE id=%s',(state['job_id'],)).fetchone();accepted=job['payload']
  effective=native.settings(accepted['input']['prompt'],accepted['parameters'])
  checks['accepted_original_fixture']=accepted['input']['prompt']==fixture['prompt'] and effective==fixture['parameters'] and not accepted['input'].get('asset_ids') and not accepted['input'].get('attachment_ids') and not accepted['input'].get('lyrics') and not accepted['input'].get('style')
  checks['exact_canonical_pins']=all(accepted.get(key)==value for key,value in {'capability_id':CAPABILITY,'route':ROUTE,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':state['expected_image'],'adapter_digest':baseline['adapter_digest'],'price_version':'price_2026_11_v5','max_credits':225}.items())
  checks['component_pins_frozen']=accepted['limits']['component_pins']==native.COMPONENT_PINS and accepted['limits']==state['capability']['limits'] and accepted['limits']['max_execution_seconds']==900
  checks['canonical_owner_project']=job['workspace_id']=='workspace_alpha' and job['user_id']=='user_alice' and job['project_id']==state['project_id']
  checks['one_project_job']=conn.execute('SELECT count(*) n FROM jobs WHERE project_id=%s AND workspace_id=%s',(state['project_id'],'workspace_alpha')).fetchone()['n']==1
  checks['settled225']=job['state']=='completed' and job['charge_state']=='settled' and job['max_credits']==225 and job['charged_credits']==225 and job['released_credits']==0
  attempts=conn.execute('SELECT route,state,usage FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchall()
  outbox=conn.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s',(job['id'],)).fetchall()
  settlements=conn.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN('settle','release')",(job['id'],)).fetchone()['n']
  purge=conn.execute('SELECT state,attempts,last_error_class FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
  checks['one_native_inference_intent']=len(attempts)==1 and attempts[0]['route']==ROUTE
  checks['one_outbox_dispatch']=len(outbox)==1 and outbox[0]['attempts']==1 and outbox[0]['done'] is True and outbox[0]['lease_until'] is None
  checks['one_settlement']=settlements==1;checks['canonical_native_purge_done']=bool(purge and purge['state']=='done')
  lots=conn.execute("SELECT id,source,origin,available,held,frozen,expires_at FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall()
  fixed=lambda rows:[{k:str(v) for k,v in row.items() if k not in {'available','held'}} for row in rows]
  checks['no_funding_mutation']=fixed(lots)==fixed(baseline['lots'])
  checks['exact_wallet_delta']=sum(row['available'] for row in lots)==sum(row['available'] for row in baseline['lots'])-225
  checks['held_zero']=sum(row['held'] for row in lots)==0;checks['controls_unchanged']=controls(conn)==baseline['controls_sha256']
  global_invariants={'unbalanced_journals':conn.execute('SELECT count(*) n FROM(SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q').fetchone()['n'],
   'wallet_projection_drift':conn.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT coalesce(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT coalesce(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n']}
  checks['global_financial_invariants']=not any(global_invariants.values())
  safe_job={k:v for k,v in job.items() if k not in {'payload','result'}}
  ledger={'job':safe_job,'native_intents':attempts,'outbox':outbox,'settlement_journals':settlements,'runtime_purge':purge,'global_financial_invariants':global_invariants,'accepted_parameters':accepted['parameters'],'effective_parameters':effective,'funding_source':accepted.get('funding_source'),'limits':accepted['limits']}
 native_receipt=None
 if checks['canonical_native_purge_done']:
  config,token=native.configuration()
  with httpx.Client(timeout=5,trust_env=False,follow_redirects=False) as client:
   response=client.get(config['base_url']+'/v1/media/'+state['job_id'],headers={'Authorization':'Bearer '+token,'X-Workspace-ID':'workspace_alpha'})
  receipt=response.json();checks['native_artifact_erased']=response.status_code==200 and receipt.get('artifact_purged') is True and receipt.get('purge_requested') is True and 'video_base64' not in receipt and 'audio_base64' not in receipt
  native_receipt={key:receipt.get(key) for key in ['request_id','job_id','workspace_id','state','artifact_purged','purge_requested']}
 else:checks['native_artifact_erased']=False
 return {'checks':checks,'ledger':ledger,'native_receipt':native_receipt,'independent_decode':{'sha256':sha(path),'size_bytes':path.stat().st_size,'native_validation':metadata,'confined_probe':full},'residents_before':baseline['residents'],'residents_after':inventory()}
def browser(folder,observe,smoke=False):
 config=folder/'playwright.mjs';index=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
 suffix='observation-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') if observe else 'initial'
 config.write_text('import {defineConfig} from '+json.dumps(str(index))+';export default defineConfig('+json.dumps({'testDir':str(Path(__file__).parent),'testMatch':'main_canary.spec.ts','timeout':1050000,'workers':1,'retries':0,'reporter':[['json',{'outputFile':str(folder/(suffix+'-playwright.json'))}]],'outputDir':str(folder/(suffix+'-output')),'use':{'trace':'off','screenshot':'off','video':'off'},'projects':[{'name':'chromium','use':{'browserName':'chromium'}}]})+');\n')
 env={**os.environ,'TULSHE_VIDEO720_MAIN_CANARY':'1','TULSHE_VIDEO720_CANARY_STATE':str(folder/'state.json'),'TULSHE_VIDEO720_OBSERVE_ONLY':'1' if observe else '0','TULSHE_VIDEO720_SMOKE_ONLY':'1' if smoke else '0','PLAYWRIGHT_NO_COPY_PROMPT':'1'}
 cmd=[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),str(ROOT/'apps/web/node_modules/@playwright/test/cli.js'),'test','--config',str(config)]
 with (folder/(suffix+'-runner.log')).open('w') as log:
  try:return subprocess.run(cmd,cwd=ROOT/'apps/web',env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1080).returncode
  except subprocess.TimeoutExpired:return 124
def main():
 parser=argparse.ArgumentParser(description=__doc__);group=parser.add_mutually_exclusive_group(required=True)
 group.add_argument('--run',action='store_true');group.add_argument('--smoke',action='store_true',help='UI fields only; no project, quote or job submission.');group.add_argument('--observe-only',type=Path);group.add_argument('--collect-only',type=Path)
 parser.add_argument('--expected-image');args=parser.parse_args();os.umask(0o077);runtime_environment()
 if args.run or args.smoke:
  if not args.expected_image or not re.fullmatch(r'sha256:[a-f0-9]{64}',args.expected_image):parser.error('The coordinator must supply the tested --expected-image pin')
  for prior in PRIVATE.glob('*/state.json'):
   if json.loads(prior.read_text()).get('job_intent'):raise RuntimeError('A video720 generation intent already exists; use observation or collection without generation')
  baseline=preflight(args.expected_image);stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3);folder=PRIVATE/stamp;folder.mkdir(parents=True,mode=0o700)
  from services.workers.media.native.video720 import SOURCE_FILES
  names=list(dict.fromkeys([*FILES,*SOURCE_FILES,*(['infra/gpu/video720_runtime.py'] if (ROOT/'infra/gpu/video720_runtime.py').exists() else [])]))
  baseline['source_sha256']={name:sha(ROOT/name) for name in names}
  write(folder/'baseline.json',baseline)
  write(folder/'state.json',{'stamp':stamp,'input_fixture':str(ROOT/'tests/verification/video720/input.json'),'download_path':str(folder/'download.mp4'),'expected_image':args.expected_image,'expected_release':RELEASE,'expected_checkpoint':CHECKPOINT,'project_name':'Engineering canary - upscaled 720p - '+stamp})
 else:
  folder=(args.observe_only or args.collect_only).resolve()
  if folder.parent!=PRIVATE.resolve() or folder.is_symlink():parser.error('Select an exact retained private main-canary run folder')
  baseline=json.loads((folder/'baseline.json').read_text());stamp=folder.name
 code=0 if args.collect_only else browser(folder,bool(args.observe_only),args.smoke);state=json.loads((folder/'state.json').read_text());evidence=None;failure=None
 if state.get('manifest'):
  until=time.monotonic()+90
  while True:
   try:evidence=canonical(state,baseline,folder)
   except Exception as exc:failure=type(exc).__name__;break
   if evidence['checks']['canonical_native_purge_done'] or time.monotonic()>=until:break
   time.sleep(1)
 unchanged=all(sha(ROOT/name)==value for name,value in baseline['source_sha256'].items())
 passed=code==0 and (bool(evidence) and all(evidence['checks'].values()) or args.smoke and state.get('read_only_smoke_passed') is True and inventory()==baseline['residents']) and unchanged
 # Absolute custody paths and service configuration stay in the ignored folder.
 safe_state={key:value for key,value in state.items() if key not in {'input_fixture','download_path'}}
 report={'schema_version':'1.0.0','observed_at':datetime.now(timezone.utc).isoformat(),'scope':'One actual main Chromium upscaled720 engineering job: base768x432→SR1536x864→CPU1280x720, source generated audio; no native720,6s,1080,quality,latency/yield,cost or production qualification.',
  'passed':passed,'browser_exit_code':code,'canonical_failure_class':failure,'browser':safe_state,'canonical':evidence,'source_sha256':baseline['source_sha256'],'source_unchanged_during_run':unchanged,
  'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'generation_retries':0,'no_funding_mutations':True,'no_fixture_endpoints':True,'private_diagnostics':str(folder.relative_to(ROOT)),
  'observation_only':bool(args.observe_only),'collection_only':bool(args.collect_only),'read_only_smoke':args.smoke,'kernel_gpu_seconds':None,'measured_delivered_cost':None,'production_qualified':False}
 name='result.json' if args.run else 'smoke.json' if args.smoke else ('observation-' if args.observe_only else 'followup-')+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json';path=OUTPUT/stamp/name;write(path,report)
 print(json.dumps({'passed':passed,'evidence':str(path.relative_to(ROOT)),'job_id':state.get('job_id'),'failed_checks':[key for key,value in (evidence or {}).get('checks',{}).items() if not value],'canonical_failure_class':failure}))
 if not passed:raise SystemExit(1)
if __name__=='__main__':main()
