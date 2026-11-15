"""Derive scoped web acceptance from bounded data, without predicting a result."""
import json,re,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/verification/web-backend'
ENGINES=['chromium','firefox','webkit']

def read(name,default=None):
    path=OUT/name
    return json.loads(path.read_text()) if path.exists() else default

def successful_output(value):
    return bool(value and value.get('full_playback')is True and value.get('download_sha256_verified')is True and value.get('one_submit')is True and isinstance(value.get('manifest'),dict) and re.fullmatch('[0-9a-f]{64}',str(value['manifest'].get('sha256',''))) and value['manifest'].get('synthetic')is False)

def main():
    journeys=read('journeys.json',{'reports':{}})['reports'];safety=read('safety-web.json',{'engines':{}})
    engines={}
    for engine in ENGINES:
        unique={};references=[]
        # Later packets replace the same case title, rather than adding repeated
        # budget cases when the active-job reader runs the same source file.
        for key in ['parity-'+engine,'boundaries-'+engine]:
            report=journeys.get(key)
            if report:
                references.append('journeys.json#reports.'+key)
                for case in report['cases']:unique[case['title']]=case
        for case in safety['engines'].get(engine,{}).get('cases',[]):unique[case['title']]=case
        if engine in safety['engines']:references.append('safety-web.json#engines.'+engine)
        for key in ['budget-'+engine,'active-progress-'+engine,'branch-'+engine,'provider-protocol-'+engine]:
            report=journeys.get(key)
            if report:
                references.append('journeys.json#reports.'+key)
                for case in report['cases']:unique[case['title']]=case
        cases=list(unique.values())
        engines[engine]={'passed':sum(case['status']=='passed' for case in cases),'failed':sum(case['status']not in {'passed','skipped'} for case in cases),'skipped':sum(case['status']=='skipped' for case in cases),'unique_cases':len(cases),'evidence':references}
    coverage=read('coverage.json',{'routes':[],'status_counts':{},'running_api_crosscheck':{}})
    native=read('native-real.json',{'profiles':{}});isolated=read('native-isolated-real.json',{'profiles':{}})
    conditioned=read('conditioned-isolated-real.json',{})
    ui=read('web-ui-checks.json',{'build':{'status':'NOT_RECORDED'},'unit':{'status':'NOT_RECORDED'}})
    history=read('wan-failed-history.json',{'attempts':[]});failed=history['attempts']
    failed_history={'admitted_jobs':len(failed),'charged_credits':sum(value['charged_credits']for value in failed),'released_credits':sum(value['released_credits']for value in failed),'attempts':failed,'original_three_failures':history.get('original_three_failures'),'evidence':'wan-failed-history.json'}
    admission=read('wan-current-admission.json');progress=read('wan-active-progress.json');wan=read('native-wan-real.json');current_failure=read('wan-full-budget-failure.json');current_failure=current_failure if current_failure and admission and current_failure.get('job_id')==admission.get('job_id') else None
    result_verified=successful_output(wan) and (admission is None or wan.get('job_id')==admission.get('job_id'))
    wan_state={'state':'verified_output' if result_verified else 'failed_output_validation' if current_failure else 'awaiting_verified_full_budget_output' if admission else 'unqualified','current_admission':admission,'current_failure':current_failure,'actual_progress':progress,'result':wan if result_verified else None,'output_verified':result_verified,'result_evidence':'native-wan-real.json' if result_verified else None,'failed_history':failed_history,'qualification':'Original synthetic artwork/tone mechanics only. No human/actual-person-consent, lip-sync, fidelity or production qualification. A pending admission/progress record is not a successful output.'}
    result={'schema_version':'1.1.0','collected_source_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'scope':'Backend functionality independent of native clients, exercised through desktop web. Family journeys and point-engine/identity evidence are scoped separately, never one all-prompts or production pass.',
        'desktop_engines':engines,'desktop_case_passes':sum(value['passed']for value in engines.values()),'desktop_case_failures':sum(value['failed']for value in engines.values()),'desktop_optin_skips':sum(value['skipped']for value in engines.values()),'web_build_and_unit':ui,
        'backend_routes':{'count':len(coverage['routes']),'status_counts':coverage['status_counts'],'openapi_crosscheck':coverage['running_api_crosscheck']},
        'canonical_web_profiles':{'completed_cases':sum(value.get('state')in {'completed','partial'}for value in native['profiles'].values()),'evidence':'native-real.json','qualification':'Bounded actual Create per recorded case; no human/model quality or fleet qualification.'},
        'post_isolation_web_cases':{'canonical_passes':sum(value.get('state')in {'completed','partial'}for value in isolated['profiles'].values()),'reference_conditioned_passes':int(conditioned.get('full_playback')is True and conditioned.get('download_sha256_verified')is True),'evidence':['native-isolated-real.json','conditioned-isolated-real.json'],'scope':'Fresh web cases after source-only isolation. Research may contain its two declared model stages; case counts are not counts of internal inferences.'},
        'separate_web_acceptance':{'identity':['real OIDC sign-in/restore/link/unlink/logout','mail-sink reset and old-password rejection','password-only step-up denied; real password+fresh TOTP export permitted'],'input_drafts':'branch-web.json','main_cpu_branch_sanity':'journeys.json#reports.branch-main','canonical_mocked_providers':'provider-protocol-web.json','reference_conditioned':'conditioned-real.json','original_native_audio':'native-audio-real-before-budget.json','refreshed_audio_budget':'native-audio-budget-real.json','dedicated_cache':'cache-real.json','cpu_training_registry':'training-web.json','music_training_mechanics':'music-training-real.json','staff_operations':'journeys.json#reports.staff-operations'},
        'wan_integration':wan_state,
        'remaining_boundaries':['Real supplier approval/credentials/authentic invoice stores and vendor canaries; local simulations do not qualify vendors.','Real payment/store account and product qualification; channels stay disabled without approved evidence.','Native APNs/FCM and bearer OIDC variants are excluded from this web-only task; no unsupported Web Push is advertised.','Human screen-reader, model/content/locale/fidelity and actual-person-consent qualification; automated browser/synthetic artwork tests are scoped evidence.','Actual mobile Safari/device/signing/store acceptance and representative fleet SLO, capacity, failover/cost/load gates.','Destructive live restore, key retirement and human promotion attestations stay operator-only; staff web exposes bounded verification and fenced current-cell actions.'],
        'historical_audit':'The original193-row audit remains separate. Excluded native rows are not silently marked complete.'}
    (OUT/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'desktop_case_passes':result['desktop_case_passes'],'desktop_optin_skips':result['desktop_optin_skips'],'wan_output_verified':result_verified,'prior_wan_failures':len(failed),'prior_released_credits':failed_history['released_credits']}))

if __name__=='__main__':main()
