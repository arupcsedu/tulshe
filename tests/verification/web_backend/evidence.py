"""Publish bounded web acceptance evidence without traces, cookies or auth URLs.

The source reports remain in ignored private directories. Their SHA256 binds the
bounded case results; historical working-tree runs are not relabelled clean.
"""
from pathlib import Path
import hashlib,json,subprocess

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/verification/web-backend'
REPORTS={
 'core-firefox':'core-firefox', 'core-webkit-initial':'core-webkit',
 'chromium-combined':'web-final-chromium','editor-selector-fixed':'editor-chromium-fixed',
 'project-edges-initial':'project-edge-chromium','master-canonical-fixed':'master-canonical-chromium',
 'identity-link-initial':'identity-link','identity-link-fixed':'identity-final-draft',
 'identity-recovery':'identity-reset-fixed','identity-mfa':'identity-mfa-fresh',
 'reference-delete-initial':'conditioned-delete','reference-delete-fixed':'conditioned-delete-fixed',
 'reference-playback-firefox-initial':'conditioned-firefox',
 'reference-playback-firefox-fixed':'conditioned-firefox-codecs','reference-playback-webkit':'conditioned-webkit',
 'cpu-training':'training-web','staff-operations':'operations-web','music-training':'music-training-web',
 'provider-simulators':'providers-web','native-profiles':'native-canonical','research-profiles':'research-canonical',
 'image-runtime-initial':'image-hardened-web','image-runtime-fixed':'image-hardened-web-fixed',
 'dedicated-cache-initial':'cache-web','dedicated-cache-fixed':'cache-web-fixed',
 'native-audio-selector-initial':'native-audio-chromium','native-audio':'native-audio-chromium-fixed',
 'native-wan-initial':'native-wan-chromium','native-wan':'native-wan-chromium-fixed',
 'native-wan-gpu-t5':'native-wan-gpu-t5-chromium',
 'boundaries-initial':'boundaries-chromium','boundaries-setup-initial':'boundaries-chromium-fixed',
 'boundaries-chromium':'batch-chromium-fixed','boundaries-firefox':'boundaries-firefox','boundaries-webkit':'boundaries-webkit',
 'native-isolation-gpu0':'native-isolation-gpu0','native-isolation-gpu2':'native-isolation-gpu2','native-isolation-gpu4':'native-isolation-gpu4','conditioned-isolation':'conditioned-isolation-chromium',
 'parity-chromium':'parity-chromium','parity-firefox':'parity-firefox','parity-webkit':'parity-webkit',
 'budget-chromium':'progress-budget-chromium-fixed','budget-firefox':'progress-budget-firefox','budget-webkit':'progress-budget-webkit',
 'active-progress-chromium':'progress-active-chromium','active-progress-firefox':'progress-active-firefox','active-progress-webkit':'progress-active-webkit',
 'native-wan-full-budget':'native-wan-temporal-3000-chromium','native-audio-refreshed-budget':'native-audio-budget-chromium',
 'provider-protocol-chromium':'provider-protocol-chromium','provider-protocol-firefox':'provider-protocol-final-firefox','provider-protocol-webkit':'provider-protocol-final-webkit','provider-protocol-parallel-firefox':'provider-protocol-firefox','provider-protocol-parallel-webkit':'provider-protocol-webkit',
 'branch-main':'branch-main-chromium',
 'branch-chromium':'branch-accepted-chromium','branch-firefox':'branch-accepted-firefox','branch-webkit':'branch-accepted-webkit',
 'branch-cwd-initial':'branch-isolated-chromium-initial-cwd','branch-cwd-second':'branch-isolated-final-chromium',
}

def specs(suite):
 yield from suite.get('specs',[])
 for child in suite.get('suites',[]):yield from specs(child)

def bounded_report(path):
 raw=path.read_bytes();report=json.loads(raw);cases=[]
 for suite in report['suites']:
  for spec in specs(suite):
   for test in spec['tests']:
    result=test['results'][-1]
    cases.append({'title':spec['title'],'test_source':spec['file']+':'+str(spec['line']),
                  'engine':test['projectName'],'status':result['status'],'duration_ms':result['duration']})
 return {'private_report_sha256':hashlib.sha256(raw).hexdigest(),'started_at':report['stats']['startTime'],
         'duration_ms':report['stats']['duration'],'counts':{key:report['stats'][key] for key in ['expected','skipped','unexpected','flaky']},
         'source_footprint':'Historical coordinated working-tree run; exact execution SHA is not inferred from the later collection SHA.',
         'cases':cases}

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 reports={}
 for key,stem in REPORTS.items():
  path=ROOT/'apps/web/test-results'/f'{stem}-results.json'
  if not path.exists():continue
  value=bounded_report(path)
  if key.startswith('parity-'):
   p=ROOT/'.data/run/web-parity'/(key.removeprefix('parity-')+'-footprint.json')
   if p.exists():value['source_footprint']=json.loads(p.read_text())
  reports[key]=value
 (OUT/'journeys.json').write_text(json.dumps({'schema_version':'1.0.0','collected_at_source_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
   'scope':'Actual local web/public API acceptance. Case-level proof does not claim every route permutation, human quality, production readiness or a deployed fleet SLO.',
   'raw_evidence_policy':'Private Playwright traces and identity recovery URLs are Git-ignored and mode0700/0600. Only titles, counts, durations and hashes are published.',
   'reports':reports},indent=2)+'\n')
 native_path=ROOT/'.data/run/web-native-results.json'
 if native_path.exists():
  native=json.loads(native_path.read_text())
  (OUT/'native-real.json').write_text(json.dumps({'schema_version':'1.0.0','profiles':native,'successful_profile_count':len(native),
   'source_footprint':'Coordinated mixed source snapshots; accepted manifests bind exact model/checkpoint/runtime/release pins. No new inference was performed to collect this file.',
   'image_runtime_initial_failure':{'job_id':'job_764535651d7b4197a9de77aee06f9a2d','state':'failed','charged_credits':0,'released_credits':20,
    'cause':'libgomp thread creation failed under the hardened pids ceiling. Root bounded CPU libraries/Torch threads and preserved this failed/refunded attempt; it was not replayed.',
    'browser_report':'journeys.json#reports.image-runtime-initial'},
   'image_runtime_fresh_success':{'job_id':'job_06291cbf10f34b3e9ad5776ee8c3c6a9','browser_report':'journeys.json#reports.image-runtime-fixed'},
   'qualification':'Point integration through actual web Create and local native engines. No semantic/fidelity/human quality, sustained load, fleet or production qualification.'},indent=2)+'\n')
 for source,target in [('web-cache-result.json','cache-real.json'),('web-music-training.json','music-training-real.json'),('web-native-audio-result.json','native-audio-real.json'),('web-native-wan-result.json','native-wan-real.json'),('web-native-wan-job.json','wan-current-admission.json'),('web-native-wan-progress.json','wan-active-progress.json')]:
  path=ROOT/'.data/run'/source
  if path.exists():(OUT/target).write_text(json.dumps(json.loads(path.read_text()),indent=2)+'\n')
 print(json.dumps({'reports':len(reports),'output':str(OUT.relative_to(ROOT))}))

if __name__=='__main__':main()
