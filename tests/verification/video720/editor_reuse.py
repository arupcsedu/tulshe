"""Opt-in single existing-source two-second main CPU export; no inference/upload."""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,sys,time
from datetime import datetime,timezone
from fractions import Fraction
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from main_canary import runtime_environment,inventory,sha,write
PRIVATE=ROOT/'.data/video720-editor-reuse';OUT=ROOT/'artifacts/verification/video720/editor-reuse'
ORIGINAL='artifacts/verification/video720/actual-web/20261120T143427Z-2f77fb/result.json'
SOURCES=['tests/verification/video720/editor_reuse.py','tests/verification/video720/editor_reuse.spec.ts','tests/verification/video720/main_canary.py','apps/web/src/project/ProjectDetail.tsx','apps/web/src/AssetViewer.tsx','services/api/editing.py','services/api/worker.py','services/workers/media/editor.py','services/workers/media/codec.py','services/asset_processing/client.py','services/asset_processing/worker.py']
def preflight():
 from services.api.db import transaction
 from services.asset_processing.client import configuration
 original=json.loads((ROOT/ORIGINAL).read_text());assert original['passed'] is True
 asset=original['browser']['manifest']
 with transaction() as c:
  c.execute('SET TRANSACTION READ ONLY')
  source=c.execute('SELECT id,filename,status,checksum,size_bytes,metadata,expires_at FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s',(asset['asset_id'],'workspace_alpha',asset['project_id'])).fetchone()
  project=c.execute('SELECT id,revision,timeline FROM projects WHERE id=%s',(asset['project_id'],)).fetchone()
  if not source or source['status']!='ready' or source['checksum']!=asset['sha256'] or project['timeline'].get('clips'):raise RuntimeError('The original source must be ready, unchanged and have an empty initial timeline')
  if c.execute("SELECT count(*) n FROM jobs WHERE project_id=%s AND payload->>'route'='editor-export'",(asset['project_id'],)).fetchone()['n']:raise RuntimeError('An export already exists; never submit another automatically')
  lots=c.execute("SELECT id,source,origin,available,held,frozen,expires_at FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall()
  attempts=c.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']
 return {'original_receipt_sha256':sha(ROOT/ORIGINAL),'source':{key:source[key] for key in ['id','filename','status','checksum','size_bytes','expires_at']},'source_manifest':source['metadata']['manifest'],'project':project,'lots':lots,'global_inference_intents':attempts,'residents':inventory(),'decoder_image_digest':configuration()['image_id'],'source_sha256':{name:sha(ROOT/name) for name in SOURCES}}
def collect(state,baseline,folder):
 from services.api.db import transaction
 from services.asset_processing.client import probe,configuration
 asset=state['manifest'];path=folder/'excerpt.mp4'
 full=probe(path,count_frames=True,timeout=60,max_duration_seconds=2.1,max_width=1280,max_height=720,max_tracks=2,max_frame_rate=24,max_frames=48)
 video=[s for s in full['streams'] if s['codec_type']=='video'];audio=[s for s in full['streams'] if s['codec_type']=='audio']
 checks={'browser_complete':state.get('browser_passed') is True,'one_export_post':state.get('job_post_count')==1,'no_uploads':state.get('source_upload_posts')==0,'no_external_browser_requests':not state.get('unexpected_external_request'),
  'normal_speed_playback':state.get('normal_speed_full_playback') is True,'source_download_unchanged':state.get('original_download_sha256_unchanged') is True,'download_hash':sha(path)==asset['sha256'] and path.stat().st_size==asset['size_bytes'],
  'original_canary_receipt_immutable':sha(ROOT/ORIGINAL)==baseline['original_receipt_sha256'],'all11_residents_unchanged':inventory()==baseline['residents'],
  'confined_full_decode':full.get('_sandbox',{}).get('full_decode') is True and full['_sandbox']['image_id']==baseline['decoder_image_digest']==configuration()['image_id'],
  'exact_two_second_video':len(video)==1 and (video[0]['width'],video[0]['height'],video[0]['codec_name'],int(video[0]['nb_read_frames']))==(1280,720,'h264',48) and Fraction(video[0]['avg_frame_rate'])==24 and abs(float(video[0]['duration'])-2)<.00001,
  'two_second_stereo_audio':len(audio)==1 and audio[0]['codec_name']=='aac' and int(audio[0]['sample_rate'])==48000 and audio[0]['channels']==2 and abs(float(audio[0]['duration'])-2)<.03,'exactly_two_tracks':len(full['streams'])==2}
 with transaction() as c:
  c.execute('SET TRANSACTION READ ONLY')
  job=c.execute('SELECT id,user_id,workspace_id,project_id,state,charge_state,max_credits,charged_credits,released_credits,payload FROM jobs WHERE id=%s',(state['job_id'],)).fetchone();q=job.pop('payload');timeline=q['input']['timeline']
  expected={'asset_id':state['source_asset_id'],'offset_ms':1000,'duration_ms':2000,'fade_in_ms':0,'fade_out_ms':0}
  checks['exact_frozen_timeline']=timeline['clips']==[expected] and (timeline['width'],timeline['height'])==(1280,720) and not timeline['master_asset_id'] and not timeline['captions'] and q['input']['timeline_revision']==baseline['project']['revision']+1
  checks['canonical_cpu_profile']=q['route']=='editor-export' and q['capability_id']=='export-mp4' and q['environment_profile']=='cpu-dev' and q['price_version']=='price_2026_11_v5'
  checks['settled5']=job['state']=='completed' and job['charge_state']=='settled' and (job['max_credits'],job['charged_credits'],job['released_credits'])==(5,5,0)
  checks['canonical_owner_project']=(job['user_id'],job['workspace_id'],job['project_id'])==('user_alice','workspace_alpha',state['project_id'])
  settlements=c.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN('settle','release')",(job['id'],)).fetchone()['n'];outbox=c.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
  attempts=c.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n'];global_attempts=c.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n'];purges=c.execute('SELECT count(*) n FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()['n']
  checks['one_settlement']=settlements==1;checks['one_outbox']=outbox['attempts']==1 and outbox['done'] is True and outbox['lease_until'] is None
  checks['no_new_inference_intent']=attempts==0 and global_attempts==baseline['global_inference_intents'];checks['no_native_purge_applicable']=purges==0
  checks['one_project_export']=c.execute("SELECT count(*) n FROM jobs WHERE project_id=%s AND payload->>'route'='editor-export'",(state['project_id'],)).fetchone()['n']==1
  source=c.execute('SELECT id,status,checksum,size_bytes,metadata,expires_at FROM assets WHERE id=%s',(state['source_asset_id'],)).fetchone()
  checks['original_source_immutable']=source['status']=='ready' and source['checksum']==state['source_sha256'] and source['size_bytes']==state['source_size_bytes'] and source['metadata']['manifest']==baseline['source_manifest']
  checks['derived_lineage_retained']=asset.get('originals_immutable') is True and asset.get('source_assets')==[{'asset_id':state['source_asset_id'],'sha256':state['source_sha256'],'offset_ms':1000,'duration_ms':2000,'order':0}] and asset.get('timeline_revision')==baseline['project']['revision']+1
  checks['retention_not_extended']=datetime.fromisoformat(asset['expires_at'])<=source['expires_at']
  lots=c.execute("SELECT id,source,origin,available,held,frozen,expires_at FROM credit_lots WHERE workspace_id='workspace_alpha' ORDER BY id").fetchall();fixed=lambda rows:[{k:str(v) for k,v in row.items() if k not in {'available','held'}} for row in rows]
  checks['no_funding_mutation']=fixed(lots)==fixed(baseline['lots']);checks['exact_wallet_delta']=sum(row['available'] for row in lots)==sum(row['available'] for row in baseline['lots'])-5;checks['held_zero']=sum(row['held'] for row in lots)==0
  checks['journals_balanced']=c.execute('SELECT count(*) n FROM(SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q').fetchone()['n']==0
 return {'checks':checks,'job':job,'accepted_timeline':timeline,'timeline_revision':q['input']['timeline_revision'],'settlement_journals':settlements,'outbox':outbox,'inference_intents':attempts,'global_inference_intents_before':baseline['global_inference_intents'],'global_inference_intents_after':global_attempts,'native_purge_not_applicable':purges==0,'source_manifest':baseline['source_manifest'],'decode':full}
def run_browser(folder,observe):
 config=folder/'playwright.mjs';index=ROOT/'apps/web/node_modules/@playwright/test/index.mjs';prefix='observation-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') if observe else 'initial'
 config.write_text('import {defineConfig} from '+json.dumps(str(index))+';export default defineConfig('+json.dumps({'testDir':str(Path(__file__).parent),'testMatch':'editor_reuse.spec.ts','timeout':180000,'workers':1,'retries':0,'reporter':[['json',{'outputFile':str(folder/(prefix+'-playwright.json'))}]],'outputDir':str(folder/(prefix+'-output')),'use':{'trace':'off','screenshot':'off','video':'off'},'projects':[{'name':'chromium','use':{'browserName':'chromium'}}]})+');\n')
 env={**os.environ,'TULSHE_VIDEO720_EDITOR':'1','TULSHE_VIDEO720_EDITOR_STATE':str(folder/'state.json'),'TULSHE_VIDEO720_EDITOR_OBSERVE':'1' if observe else '0','PLAYWRIGHT_NO_COPY_PROMPT':'1'}
 cmd=[str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),str(ROOT/'apps/web/node_modules/@playwright/test/cli.js'),'test','--config',str(config)]
 with (folder/(prefix+'-runner.log')).open('w') as log:
  try:return subprocess.run(cmd,cwd=ROOT/'apps/web',env=env,stdout=log,stderr=subprocess.STDOUT,timeout=210).returncode
  except subprocess.TimeoutExpired:return 124
def main():
 parser=argparse.ArgumentParser(description=__doc__);group=parser.add_mutually_exclusive_group(required=True);group.add_argument('--run',action='store_true');group.add_argument('--observe-only',type=Path);group.add_argument('--collect-only',type=Path);args=parser.parse_args();os.umask(0o077);runtime_environment()
 if args.run:
  for prior in PRIVATE.glob('*/state.json'):
   if json.loads(prior.read_text()).get('export_intent'):raise RuntimeError('An export intent exists; never automatically submit another export')
  baseline=preflight();stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ');folder=PRIVATE/stamp;folder.mkdir(parents=True,mode=0o700)
  source=baseline['source'];write(folder/'baseline.json',baseline);write(folder/'state.json',{'stamp':stamp,'source_asset_id':source['id'],'source_filename':source['filename'],'source_sha256':source['checksum'],'source_size_bytes':source['size_bytes'],'project_id':baseline['project']['id'],'download_path':str(folder/'excerpt.mp4')})
 else:
  folder=(args.observe_only or args.collect_only).resolve()
  if folder.parent!=PRIVATE.resolve() or folder.is_symlink():parser.error('Select an exact retained video720 editor run folder')
  baseline=json.loads((folder/'baseline.json').read_text());stamp=folder.name
 code=0 if args.collect_only else run_browser(folder,bool(args.observe_only));state=json.loads((folder/'state.json').read_text());evidence=None;failure=None
 if state.get('manifest') and (folder/'excerpt.mp4').exists():
  try:evidence=collect(state,baseline,folder)
  except Exception as exc:failure=type(exc).__name__
 unchanged=all(sha(ROOT/name)==value for name,value in baseline['source_sha256'].items());passed=code==0 and bool(evidence) and all(evidence['checks'].values()) and unchanged
 report={'schema_version':'1.0.0','observed_at':datetime.now(timezone.utc).isoformat(),'scope':'One actual main Chromium CPU-only2-second MP4 excerpt from the retained upscaled720 model asset; no new generation or upload.','passed':passed,'browser_exit_code':code,'canonical_failure_class':failure,'browser':{k:v for k,v in state.items() if k!='download_path'},'canonical':evidence,'source_sha256':baseline['source_sha256'],'source_unchanged_during_run':unchanged,'original_generation_receipt':ORIGINAL,'original_generation_receipt_sha256':baseline['original_receipt_sha256'],'git_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'no_funding_mutations':True,'new_model_calls':0,'generation_retries':0,'observation_only':bool(args.observe_only),'collection_only':bool(args.collect_only),'private_diagnostics':str(folder.relative_to(ROOT))}
 name='result.json' if args.run else ('observation-' if args.observe_only else 'followup-')+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.json';path=OUT/stamp/name;write(path,report)
 print(json.dumps({'passed':passed,'evidence':str(path.relative_to(ROOT)),'job_id':state.get('job_id'),'failed_checks':[k for k,v in (evidence or {}).get('checks',{}).items() if not v],'canonical_failure_class':failure}))
 if not passed:raise SystemExit(1)
if __name__=='__main__':main()
