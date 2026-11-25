"""Committed-source, owned-PG CPU/API/browser framing campaign.

Importing this module starts nothing. The original maximum-editor campaign is
never invoked; only its reviewed environment and exact decoder cleanup helpers
are reused for this separate four-second original corpus.
"""
from __future__ import annotations

from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from .support import ROOT,OWNED,file_hash,free_port,port_released,released,resolve_node,sources,stop,utc,write_json

IMAGE='sha256:036541449bce52ee2c5243deb1314fd1d3bbf91f8adcbbbb9fd712b78eaab7ff'
ZERO=('held_credits','inference_intents','runtime_purges','nonterminal_jobs',
      'pending_outbox','unbalanced_journals','admin_actions')
EMPTY=('worker_errors','unexpected_subprocesses','outbound_http_attempts',
       'production_attempt_files','production_plaintext_files',
       'production_concat_directories','decoder_staging_files')


def committed_source():
    """No resource creation until all reviewed source is committed and clean."""
    dirty=subprocess.check_output(['git','status','--porcelain','--untracked-files=all'],cwd=ROOT,text=True)
    if dirty:raise RuntimeError('Commit the complete reviewed framing source before execution')
    for name in OWNED:
        path=ROOT/name
        values=[str(p.relative_to(ROOT)) for p in path.rglob('*')
                if p.is_file() and '__pycache__' not in p.parts] if path.is_dir() else [name]
        subprocess.run(['git','ls-files','--error-unmatch',*values],cwd=ROOT,
                       check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),sources()


def junit(path):
    suites=list(ET.parse(path).getroot().iter('testsuite'))
    return {key:sum(int(s.get(key,'0')) for s in suites) for key in ('tests','failures','errors','skipped')}


def residual(path):
    return [{'relative':str(p.relative_to(path)),'bytes':p.stat().st_size}
            for p in path.rglob('*') if p.is_file() and not p.is_symlink()] if path.exists() else []


def canonical_checks(value,receipt):
    assert receipt['passed'] is True and receipt['job_posts']==5
    assert len(receipt['sources'])==5 and receipt['unexpected_origins']==[]
    assert len(value['jobs'])==4 and value['settlements']==4 and value['result_events']==3
    assert sum(row['charged_credits'] for row in value['jobs'])==15
    assert sum(row['released_credits'] for row in value['jobs'])==5
    assert sorted(row['state'] for row in value['jobs'])==['cancelled','completed','completed','completed']
    assert all(value[key]==0 for key in ZERO)
    assert all(value[key]==[] for key in EMPTY)
    assert value['torch_imported'] is False and value['worker_active'] is False
    assert len(value['decoder_calls'])<=64
    original_ids={row['asset_id'] for row in receipt['sources']}
    originals=[row for row in value['verified_originals'] if row['asset_id'] in original_ids]
    assert len(originals)==5 and {row['asset_id'] for row in originals}==original_ids
    assert all(row['encrypted_at_rest'] and row['decrypted_original_sha256_exact'] for row in originals)
    assert len(value['settlement_rows'])==len({row['job_id'] for row in value['settlement_rows']})==4
    return {'jobs':4,'settlements':4,'result_events':3,'charged_credits':15,
            'released_credits':5,'held_credits':0,'job_posts':5,'original_uploads':5,
            'actual_originals_encrypted_and_hash_exact':True}


def run():
    released()
    if not os.environ.get('TULSHE_CLIP_FRAMING_DECODE_RUNTIME_FILE'):
        raise RuntimeError('An explicit approved offline decoder runtime file is required')
    # All imports below are generic custody/transport utilities, not app config.
    import httpx
    import psycopg
    from psycopg import sql
    from tests.verification.owned_postgres import owned_postgres
    from tests.verification.account_export_envelope.support import ProcessSampler
    from tests.verification.editor_envelope.browser import (
        decoder_pin,environment,cleanup_decoders,cleanup_concat_directories)
    from .originals import make_originals
    os.umask(0o077)
    head,before=committed_source()
    os.environ['TULSHE_EDITOR_ENVELOPE_DECODE_RUNTIME_FILE']=os.environ['TULSHE_CLIP_FRAMING_DECODE_RUNTIME_FILE']
    pin_path,pin=decoder_pin()
    if pin['image_id']!=IMAGE or pin.get('network')!='none' or pin.get('gpu') is not False:
        raise RuntimeError('Only the approved cached offline CPU decoder may be used')
    node=resolve_node();deps=ROOT/'apps/web/node_modules'
    if not deps.is_dir() or shutil.disk_usage('/dev/shm').free<512*1024**2 or shutil.disk_usage(ROOT).free<2*1024**3:
        raise RuntimeError('Cached web dependencies, 512 MiB RAM scratch and 2 GiB disk are required')
    python=ROOT/'.venv/bin/python'
    if not python.is_file():raise RuntimeError('Existing project Python environment required')
    started=time.monotonic()
    nonce=secrets.token_hex(12);schema='qa_editor_envelope_'+nonce
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)
    folder=ROOT/'.data/clip-framing'/stamp;folder.mkdir(parents=True,mode=0o700)
    scratch=Path('/dev/shm')/('qa-editor-envelope-'+nonce);scratch.mkdir(mode=0o700)
    scratch_identity=(scratch.stat().st_dev,scratch.stat().st_ino,scratch.stat().st_uid)
    for name in ('downloads','decode','tmp'):(scratch/name).mkdir(mode=0o700)
    for name in ('control.key','signing.key'):(folder/name).write_text(secrets.token_urlsafe(48))
    local_pin=folder/'decode-runtime.json';shutil.copyfile(pin_path,local_pin)
    ports={}
    for role in ('api','web'):
        port=free_port()
        while port in {*ports.values(),5432,55432,8000,5173,18210}:port=free_port()
        ports[role]=port
    out={'passed':False,'schema_version':'1.0.0','source_commit':head,'source_before':before,
         'started_at':utc(),'schema':schema,'ports':ports,'scratch':str(scratch),
         'decoder_image_id':IMAGE,'decoder_pin_sha256':file_hash(local_pin),
         'scope':'New original four-second clip framing. Actual public API, browser, pinned CPU decoder and independent original-pixel/S16-audio checks. No model, human or production qualification.',
         'main_database_touched':False,'main_application_rows_modified':False}
    processes=[];handles=[];created=False;sampler=ProcessSampler();sampler.start()
    client=None;env=None;phase='owned-postgres';base='http://127.0.0.1:'+str(ports['api'])
    control={'X-Editor-Fixture-Key':(folder/'control.key').read_text().strip()}
    def launch(role,command,cwd=ROOT):
        handle=(folder/(role+'.log')).open('w');handles.append(handle)
        process=subprocess.Popen(command,cwd=cwd,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
        processes.append((role,process));sampler.add(role,process)
        return process
    try:
        with owned_postgres(folder/'postgres') as (dsn,_receipt):
            env=environment(folder,schema,ports,dsn,scratch,local_pin)
            env.update(TULSHE_CLIP_FRAMING_EXECUTION_RELEASE='1',TULSHE_VERIFY_DATABASE_URL=dsn,
                TULSHE_CLIP_FRAMING_PG_RECEIPT=str(folder/'postgres/custody.json'),
                TULSHE_CLIP_FRAMING_RUN_FOLDER=str(folder),
                NODE_DISABLE_COMPILE_CACHE='1',PWTEST_CACHE_DIR=str(folder/'node-cache'))
            env['PATH']=str(node.parent)+':'+env.get('PATH','/usr/bin:/bin')
            client=httpx.Client(timeout=15,trust_env=False,headers=control)
            try:
                phase='originals';write_json(folder/'original-manifest.json',make_originals(scratch/'originals'))
                phase='api-tests'
                process=launch('api-tests',[str(python),'-B','-m','pytest','-q',
                    'tests/verification/clip_framing/test_api.py','--junitxml',str(folder/'api-junit.xml')])
                out['api_exit_code']=process.wait(timeout=180);out['api_stats']=junit(folder/'api-junit.xml')
                assert out['api_exit_code']==0 and out['api_stats']=={'tests':24,'failures':0,'errors':0,'skipped':0}
                phase='browser-schema'
                with psycopg.connect(dsn,autocommit=True,connect_timeout=5) as conn:
                    leftovers=conn.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'qa_clip_framing_%'").fetchall()
                    assert leftovers==[],'An API case schema survived its fixture cleanup'
                    conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
                created=True
                (folder/'vite.mjs').write_text(
                    'import {defineConfig} from '+json.dumps(str(deps/'vite/dist/node/index.js'))+';'
                    'import react from '+json.dumps(str(deps/'@vitejs/plugin-react/dist/index.js'))+';'
                    'export default defineConfig({root:'+json.dumps(str(ROOT/'apps/web'))+
                    ',plugins:[react()],server:{host:"127.0.0.1",strictPort:true,port:'+str(ports['web'])+
                    ',proxy:{"/v1":'+json.dumps(base)+'}}});\n')
                (folder/'playwright.mjs').write_text(
                    'import {defineConfig,devices} from '+json.dumps(str(deps/'@playwright/test/index.mjs'))+';'
                    'export default defineConfig({testDir:'+json.dumps(str(ROOT/'apps/web/tests'))+
                    ',testMatch:"clip-framing.browser.spec.ts",timeout:420000,fullyParallel:false,workers:1,retries:0,'
                    'use:{baseURL:'+json.dumps(env['TULSHE_WEB_ORIGIN'])+',trace:"retain-on-failure",actionTimeout:15000,navigationTimeout:15000},'
                    'projects:[{name:"chromium",use:{...devices["Desktop Chrome"]}}],'
                    'outputDir:'+json.dumps(str(folder/'test-output'))+',reporter:[["list"],["json",{outputFile:'+
                    json.dumps(str(folder/'report.json'))+'}]]});\n')
                phase='services'
                launch('api',[str(python),'-B','-m','tests.verification.clip_framing.fixture','--folder',str(folder),'--port',str(ports['api'])])
                launch('web',[str(node),str(deps/'vite/bin/vite.js'),'--config',str(folder/'vite.mjs')],ROOT/'apps/web')
                ready_until=time.monotonic()+60
                for url in (base+'/healthz',env['TULSHE_WEB_ORIGIN']+'/'):
                    while True:
                        if any(p.poll() is not None for role,p in processes if role in {'api','web'}):raise RuntimeError('Owned service exited before readiness')
                        try:
                            if client.get(url,timeout=2).status_code==200:break
                        except httpx.HTTPError:pass
                        if time.monotonic()>ready_until:raise TimeoutError('Owned service readiness expired')
                        time.sleep(.1)
                phase='browser'
                process=launch('browser',[str(node),str(deps/'@playwright/test/cli.js'),'test','--config',str(folder/'playwright.mjs')],ROOT/'apps/web')
                out['browser_exit_code']=process.wait(timeout=480)
                # The idle worker briefly marks itself active while polling. Stop
                # it authoritatively before requiring a stable zero-work snapshot.
                stopped=client.post(base+'/_fixture/stop',json={},timeout=50);stopped.raise_for_status()
                out['worker_stop']=stopped.json();assert out['worker_stop']=={'stopped':True,'errors':[]}
                response=client.get(base+'/_fixture/evidence');response.raise_for_status();canonical=response.json()
                write_json(folder/'canonical.json',canonical);out['canonical']=canonical
                report=json.loads((folder/'report.json').read_text())
                out['browser_stats']={key:report['stats'][key] for key in ('expected','unexpected','skipped','flaky')}
                assert out['browser_exit_code']==0 and out['browser_stats']=={'expected':1,'unexpected':0,'skipped':0,'flaky':0}
                receipt=json.loads((folder/'browser-receipt.json').read_text())
                out['checks']=json.loads((folder/'checks.json').read_text());assert len(out['checks'])>=8
                out['accounting']=canonical_checks(canonical,receipt)
                out['production_plaintext_empty_before_harness_cleanup']=True
                phase='independent-media'
                process=launch('media-verifier',[str(python),'-B','-m','tests.verification.clip_framing.verify','--folder',str(folder)])
                out['media_verifier_exit_code']=process.wait(timeout=180)
                if (folder/'media-verification.json').exists():out['independent_media']=json.loads((folder/'media-verification.json').read_text())
                assert out['media_verifier_exit_code']==0 and out['independent_media']['passed'] is True
                out['passed']=True;phase='complete'
            except BaseException as error:
                out.update(passed=False,failure_phase=phase,error_class=type(error).__name__,error_message=str(error)[:300])
            finally:
                # Stop producers before observing/cancelling any remaining owned work.
                for role,process in reversed(processes):
                    if role in {'api-tests','browser','media-verifier'}:stop(process)
                api_alive=any(role=='api' and p.poll() is None for role,p in processes)
                if api_alive:
                    try:
                        response=client.get(base+'/_fixture/evidence',timeout=10);response.raise_for_status()
                        current=response.json();out['canonical_before_cleanup']=current
                        out['failure_cleanup_cancelled_jobs']=[]
                        unfinished=[row for row in current['jobs'] if row['state'] not in {'completed','partial','failed','cancelled'}]
                        if unfinished:
                            login=client.post(base+'/v1/auth/dev-session',json={'user_id':'editor_envelope_owner'});login.raise_for_status();session=login.json()
                            headers={'Authorization':'Bearer '+session['token'],'X-Workspace-ID':'editor_envelope_workspace','X-CSRF-Token':session['csrf_token']}
                            try:
                                for job in unfinished:
                                    response=client.post(base+'/v1/jobs/'+job['id']+'/cancel',headers=headers,json={});response.raise_for_status()
                                    out['failure_cleanup_cancelled_jobs'].append(job['id'])
                            finally:
                                logout=client.post(base+'/v1/auth/logout',headers=headers);out['cleanup_session_logout_status']=logout.status_code
                        stopped=client.post(base+'/_fixture/stop',json={},timeout=50);stopped.raise_for_status();out['worker_stop']=stopped.json()
                        response=client.get(base+'/_fixture/evidence',timeout=10);response.raise_for_status();out['canonical_after_worker_stop']=response.json()
                        if out.get('passed'):
                            assert out['canonical_after_worker_stop']['jobs']==out['canonical']['jobs']
                            assert all(out['canonical_after_worker_stop'][key]==0 for key in ZERO)
                    except Exception as error:out.update(passed=False,control_cleanup_error_class=type(error).__name__)
                for _,process in reversed(processes):stop(process)
                for handle in handles:handle.close()
                out['resource_metrics']=sampler.close();out['descendant_cleanup']=sampler.cleanup_owned_descendants()
                out['owned_processes_stopped']=all(p.poll() is not None for _,p in processes) and not out['descendant_cleanup']['remaining_owned_pids']
                try:
                    out['decoder_cleanup']=cleanup_decoders(folder,scratch,IMAGE)
                    out['owned_decoders_removed']=not out['decoder_cleanup']['remaining_owned_decoders']
                    out['concat_cleanup']=cleanup_concat_directories(folder)
                    out['owned_concat_directories_removed']=not out['concat_cleanup']['remaining_owned_directories']
                except Exception as error:out.update(passed=False,decoder_cleanup_error_class=type(error).__name__)
                try:
                    with psycopg.connect(dsn,autocommit=True,connect_timeout=5) as conn:
                        leaked=[row[0] for row in conn.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'qa_clip_framing_%'").fetchall()]
                        out['api_schema_leftovers_before_harness_cleanup']=leaked
                        if leaked:out['passed']=False
                        for name in [*leaked,*([schema] if created else [])]:
                            if not re.fullmatch(r'qa_clip_framing_[0-9a-f]{24}|qa_editor_envelope_'+nonce,name):raise RuntimeError('Unknown schema custody')
                            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(name)))
                        out['disposable_schemas_removed']=not conn.execute("SELECT 1 FROM pg_namespace WHERE nspname LIKE %s OR nspname=%s",('qa_clip_framing_%',schema)).fetchall()
                except Exception as error:out.update(passed=False,schema_cleanup_error_class=type(error).__name__)
    except BaseException as error:
        out.update(passed=False,failure_phase=phase,error_class=type(error).__name__,error_message=str(error)[:300])
    finally:
        # Also handles PG-startup failure, before the inner cleanup was entered.
        for _,process in reversed(processes):stop(process)
        for handle in handles:
            if not handle.closed:handle.close()
        if 'resource_metrics' not in out:
            out['resource_metrics']=sampler.close();out['descendant_cleanup']=sampler.cleanup_owned_descendants()
        if client is not None:client.close()
        out['ports_released']=all(port_released(port) for port in ports.values())
        out['production_attempt_files_after_stop_before_delete']=residual(folder/'data/scratch')
        out['production_decoder_files_after_stop_before_delete']=residual(scratch/'decode')
        out['production_plaintext_files_after_stop_before_delete']=[p.name for pattern in ('artifact-*','account-export-*','project-copy-*','workspace-document-*') for p in scratch.glob(pattern)]
        out['owned_plaintext_manifest_before_disposal']=[{'relative':str(p.relative_to(scratch)),'bytes':p.stat().st_size,'sha256':file_hash(p)} for p in scratch.rglob('*') if p.is_file() and not p.is_symlink()]
        write_json(folder/'before-disposal.json',out)
        try:
            current=scratch.lstat()
            if scratch.is_symlink() or (current.st_dev,current.st_ino,current.st_uid)!=scratch_identity:raise RuntimeError('Private scratch identity changed')
            shutil.rmtree(scratch);out['plaintext_scratch_removed']=not scratch.exists()
            if out.get('disposable_schemas_removed') and out.get('owned_processes_stopped'):
                shutil.rmtree(folder/'data',ignore_errors=True)
                for case in folder.glob('api-*'):
                    if case.is_dir() and not case.is_symlink() and re.fullmatch(r'api-[0-9a-f]{32}',case.name):
                        shutil.rmtree(case/'data',ignore_errors=True);(case/'keys').unlink(missing_ok=True)
                for name in ('keys','control.key','signing.key','fixture.json'):(folder/name).unlink(missing_ok=True)
            out['fixture_objects_removed']=not (folder/'data').exists() and not any(p.exists() for case in folder.glob('api-*') if case.is_dir() for p in (case/'data',case/'keys'))
        except Exception as error:out.update(passed=False,plaintext_cleanup_error_class=type(error).__name__)
        receipt=folder/'postgres/custody.json'
        if receipt.exists():out['custody']=json.loads(receipt.read_text())
        out.update(source_after=sources(),completed_at=utc(),elapsed_seconds=round(time.monotonic()-started,6))
        out['source_unchanged']=out['source_before']==out['source_after']
        required=('owned_processes_stopped','owned_decoders_removed','owned_concat_directories_removed',
                  'disposable_schemas_removed','ports_released','plaintext_scratch_removed',
                  'fixture_objects_removed','source_unchanged','production_plaintext_empty_before_harness_cleanup')
        out['passed']=bool(out['passed'] and all(out.get(key) is True for key in required)
            and all(out.get('custody',{}).get(key) is True for key in ('container_removed','volume_removed','network_removed'))
            and out.get('worker_stop')=={'stopped':True,'errors':[]}
            and not out['production_attempt_files_after_stop_before_delete']
            and not out['production_decoder_files_after_stop_before_delete']
            and not out['production_plaintext_files_after_stop_before_delete']
            and not out.get('concat_cleanup',{}).get('production_leftovers_before_harness_removal',['unknown'])
            and out['elapsed_seconds']<=1200)
        out['diagnostics']={str(p.relative_to(folder)):{'sha256':file_hash(p),'bytes':p.stat().st_size}
            for p in folder.rglob('*') if p.is_file() and p.suffix in {'.json','.log','.xml','.png'} and p.name not in {'fixture.json','result.json'}}
        write_json(folder/'result.json',out)
        print(json.dumps({'passed':out['passed'],'result':str(folder/'result.json'),
            'source_commit':head,'failure_phase':out.get('failure_phase')}),flush=True)
    return 0 if out['passed'] else 1


if __name__=='__main__':raise SystemExit(run())
