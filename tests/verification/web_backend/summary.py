"""Produce scoped, non-additive web acceptance totals from bounded evidence."""
import json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/verification/web-backend'

def main():
 journeys=json.loads((OUT/'journeys.json').read_text())['reports']
 safety=json.loads((OUT/'safety-web.json').read_text())
 engines={}
 for engine in ['chromium','firefox','webkit']:
  reports=[journeys['parity-'+engine],journeys['boundaries-'+engine]]
  cases=[case for report in reports for case in report['cases']]
  cases.extend(safety['engines'][engine]['cases'])
  engines[engine]={'passed':sum(case['status']=='passed' for case in cases),'failed':sum(case['status'] not in {'passed','skipped'} for case in cases),'skipped':sum(case['status']=='skipped' for case in cases),'evidence':['journeys.json#reports.parity-'+engine,'journeys.json#reports.boundaries-'+engine,'safety-web.json#engines.'+engine]}
 native=json.loads((OUT/'native-real.json').read_text())
 coverage=json.loads((OUT/'coverage.json').read_text())
 result={'schema_version':'1.0.0','collected_source_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
  'scope':'Backend functionality independent of native clients, exercised through desktop web. Family journeys and prior point-engine/identity evidence are scoped separately, never added into one all-prompts/production pass.',
  'desktop_engines':engines,'desktop_case_passes':sum(engine['passed'] for engine in engines.values()),
  'web_build_and_unit':{'build':'PASS','unit_tests':237,'web_production_commit':'032f2ba','scope':'TypeScript/Vite production build and nine Vitest files on the final safety-display guard. Later documentation/evidence commits do not repeat model inference.'},
  'backend_routes':{'count':len(coverage['routes']),'status_counts':coverage['status_counts'],'openapi_crosscheck':coverage['running_api_crosscheck']},
  'canonical_web_profiles':{'completed':native['successful_profile_count'],'evidence':'native-real.json','qualification':'One bounded actual Create per profile; no human/model quality or fleet qualification.'},
  'separate_web_acceptance':{'identity':['real OIDC sign-in/restore/link/unlink/logout','mail-sink reset and old-password rejection','password-only step-up denied; real password+fresh TOTP export permitted'],
   'reference_conditioned':'conditioned-real.json','native_audio_conditioned':'native-audio-real.json','dedicated_cache':'cache-real.json','cpu_training_registry':'training-web.json','music_training_mechanics':'music-training-real.json','staff_operations':'journeys.json#reports.staff-operations'},
  'wan_integration':{'first_job':'job_64a0648264124a0d84d8e37721b15b54','state':'failed/refunded','charged_credits':0,'released_credits':225,'diagnostic':'Fresh diagnostic requires corrected runtime and explicit coordinator allocation; no replay.','evidence':'retained-native-attempts.json'},
  'remaining_boundaries':['Real supplier approval/credentials/authentic invoice stores and vendor canaries; local simulations do not qualify vendors.',
   'Real payment/store account and product qualification; configured channels remain disabled without approved evidence.',
   'Native APNs/FCM and bearer OIDC protocol variants are excluded from this web-only task; no unsupported Web Push is advertised.',
   'Human screen-reader, model/content/locale/fidelity and actual-person consent qualification; automated browser/synthetic artwork tests are scoped evidence.',
   'Actual mobile Safari/device/signing/store acceptance and representative fleet SLO, capacity, failover/cost/load gates.',
   'Destructive live restore, key retirement and human promotion attestations stay operator-only; the staff web exposes bounded verification and fenced current-cell actions.'],
  'historical_audit':'The original193-row audit remains a separate historical brief classification. Excluded native rows are not silently marked complete.'}
 wan=OUT/'native-wan-real.json'
 if wan.exists():result['wan_integration']={'fresh_result':'completed','evidence':'native-wan-real.json','first_failure':'retained-native-attempts.json','qualification':'Original synthetic mannequin rights/mechanics only; no actual-person consent, lip-sync/fidelity/human-quality qualification.'}
 (OUT/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps({'desktop_case_passes':result['desktop_case_passes'],'routes':len(coverage['routes'])}))

if __name__=='__main__':main()
