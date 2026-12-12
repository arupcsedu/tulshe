#!/usr/bin/env python3
"""Verify public activity/export/preparation on fresh owned CPU PostgreSQL only.

Creates private evidence and removes only its nonce-owned database resources.
Never loads the main runtime environment, activates a GPU or runs native models.
"""
from __future__ import annotations

import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from xml.etree import ElementTree

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SUITES={
    'activity':'services/api/test_job_activity_owned.py',
    'worker':'services/api/test_job_activity_worker_owned.py',
    'export':'services/api/test_data_export.py',
    'preparation':'services/api/test_model_preparation_owned.py',
}
SOURCE_PATHS=(
    'tools/verify-agent-activity.py','tests/verification/owned_postgres.py',
    'tests/verification/account_export_envelope/support.py',
    'tests/verification/cpu_http_model/support.py','tools/contracts.py',
    'services/api/activity.py','services/api/jobs.py','services/api/main.py',
    'services/api/worker.py','services/api/data_export.py','services/api/research_checkpoint.py',
    'services/api/model_preparation.py','services/api/model_preparation_worker.py',
    'services/api/safety.py','services/api/retention.py','services/api/test_operations.py',
    'services/api/test_publication_safety.py','services/api/test_safety_recovery.py',
    'services/api/migrations/043_model_preparations_wan.sql',*SUITES.values(),
)


def checksum(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_pins():return {name:checksum(ROOT/name)for name in SOURCE_PATHS}

def junit_summary(path):
    path=Path(path)
    if not 0<path.stat().st_size<=16777216:raise ValueError('Bounded JUnit output required')
    cases=ElementTree.parse(path).findall('.//testcase')
    return {'tests':len(cases),**{name:sum(case.find(tag)is not None for case in cases)
        for name,tag in(('failures','failure'),('errors','error'),('skipped','skipped'))}}


def child_environment(dsn,folder,ambient):
    # Explicit allowlist: no production DB routes, tokens, model files, proxy
    # settings or provider configuration can pass through the parent process.
    env={key:value for key,value in ambient.items()if key in{
        'HOME','USER','LOGNAME','PATH','LANG','LC_ALL','TZ'}}
    env.update(DATABASE_URL=dsn,TULSHE_VERIFY_DATABASE_URL=dsn,
        TULSHE_VERIFY_PG_CUSTODY_FILE=str(folder/'postgres/custody.json'),
        TULSHE_JOB_ACTIVITY_OWNED_TEST='1',TULSHE_MODEL_PREPARATION_OWNED_TEST='1',
        TULSHE_PROFILE='cpu-dev',TULSHE_DATA_ROOT=str(folder/'app-data'),
        TULSHE_SIGNING_KEY=secrets.token_hex(32),TULSHE_STORAGE_BACKEND='local',
        TULSHE_WRITER_FENCE_REQUIRED='0',TULSHE_MODEL_PREPARATION_ENABLED='0',
        TULSHE_SAFETY_MODE='required',TULSHE_OTEL_ENABLED='0',
        TULSHE_GPU_PROFILE='two-a100',CUDA_VISIBLE_DEVICES='',NVIDIA_VISIBLE_DEVICES='void',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONNOUSERSITE='1',
        PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONDONTWRITEBYTECODE='1')
    for feature in ('TEXT','SGLANG_TEXT','SGLANG_TEXT_64K_BF16','IMAGE','IMAGE_PAIR',
            'MEDIA','MUSIC','MUSIC120','VIDEO','VIDEO720','VIDEO_HD_720','VIDEO_HD_1080',
            'CONDITIONED','WAN_PREPARATION','RESEARCH','RESEARCH_WEB','RESEARCH_MODEL',
            'RESEARCH_WEB_REASONING','PROVIDER','MAYA','NATIVE_PRIVATE'):
        env['TULSHE_'+feature+'_ENABLED']='0'
    return env


def new_output(value=None):
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)
    target=Path(value).absolute()if value else ROOT/'.data/agent-activity-cpu'/('run-'+stamp)
    if target!=target.resolve()or not target.is_relative_to(ROOT/'.data'):
        raise ValueError('A new canonical output directory inside project .data is required')
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    target.mkdir(exist_ok=False,mode=0o700)
    if target.stat().st_uid!=os.getuid()or target.stat().st_mode&0o077:
        raise ValueError('Private output directory required')
    return target


def local_docker_only():
    host=os.getenv('DOCKER_HOST')
    if host and not host.startswith('unix://'):
        raise ValueError('A local Docker Unix socket is required')
    # DOCKER_CONTEXT takes precedence over DOCKER_HOST in the Docker CLI.
    if host and not os.getenv('DOCKER_CONTEXT'):return
    row=subprocess.run(['docker','context','inspect'],capture_output=True,text=True,
        check=True,timeout=10)
    if not json.loads(row.stdout)[0]['Endpoints']['docker']['Host'].startswith('unix://'):
        raise ValueError('A local Docker Unix socket is required')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite',action='append',choices=tuple(SUITES),
        help='Repeat to select suites; default runs activity, worker, export and preparation.')
    parser.add_argument('--output',help='New private directory inside project .data; never replace a prior run.')
    parser.add_argument('--timeout-seconds',type=int,default=900)
    args=parser.parse_args(argv)
    if not 60<=args.timeout_seconds<=3600:parser.error('Timeout must be between 60 and 3600 seconds.')
    if any(os.getenv(key)for key in('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE',
            'PGHOST','PGPORT','PGDATABASE','PGUSER')):
        parser.error('Unset alternate libpq routing variables before owned verification.')
    os.umask(0o077)
    folder=new_output(args.output)
    selected=[name for name in SUITES if name in(args.suite or SUITES)]
    result={'schema_version':'tulshe-agent-activity-owned-cpu-verification-v1',
        'passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Disposable owned CPU PostgreSQL and synthetic application fixtures; no native model or GPU qualification.',
        'suites':selected,'main_database_touched':False,'native_generation_authorized':False,
        'source_pins':source_pins(),'timed_out':False}
    try:
        local_docker_only()
        from tests.verification.owned_postgres import owned_postgres
        from tests.verification.account_export_envelope.support import ProcessSampler
        from tests.verification.cpu_http_model.support import stop
        with owned_postgres(folder/'postgres')as(dsn,_receipt):
            env=child_environment(dsn,folder,os.environ)
            log=folder/'pytest.log';report=folder/'pytest.xml'
            command=[sys.executable,'-B','-m','pytest','-q','--tb=short','-p','no:cacheprovider',
                '--basetemp='+str(folder/'pytest-tmp'),'--junitxml='+str(report),
                *[SUITES[name]for name in selected]]
            process=None;sampler=ProcessSampler();sampler.start()
            try:
                with log.open('x')as output:
                    process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=output,
                        stderr=subprocess.STDOUT,start_new_session=True)
                    sampler.add('pytest',process)
                    try:process.wait(timeout=args.timeout_seconds)
                    except subprocess.TimeoutExpired:result['timed_out']=True
            finally:
                if process is not None:stop(process)
                sampler.close();result['owned_process_cleanup']=sampler.cleanup_owned_descendants()
            result.update(exit_code=process.returncode,
                logs={path.name:checksum(path)for path in(log,report)if path.exists()})
            result['tests']=junit_summary(report)
            result['passed']=bool(process.returncode==0 and not result['timed_out']
                and result['tests']['tests']>0 and not any(result['tests'][key]for key in('failures','errors','skipped'))
                and not result['owned_process_cleanup']['remaining_owned_pids'])
    except BaseException as error:
        result.update(passed=False,error_class=type(error).__name__)
    finally:
        receipt=folder/'postgres/custody.json'
        if receipt.is_file():
            result['custody']=json.loads(receipt.read_text())
            result['custody_sha256']=checksum(receipt)
            result['passed']=bool(result['passed']and all(result['custody'].get(key)is True
                for key in('container_removed','volume_removed','network_removed')))
        else:result['passed']=False
        result['source_pins_unchanged']=source_pins()==result['source_pins']
        result['passed']=bool(result['passed']and result['source_pins_unchanged'])
        result['finished_at']=datetime.now(timezone.utc).isoformat()
        path=folder/'result.json';path.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'passed':result['passed'],'result_path':str(path),'result_sha256':checksum(path)}),flush=True)
    return 0 if result['passed']else 1


if __name__=='__main__':raise SystemExit(main())
