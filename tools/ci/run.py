"""Clean-checkout hosted CPU CI; never reuse the configured GPU application."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
REPORTS = ROOT / '.data/ci/reports'
RUNTIME = ROOT / '.data/ci/runtime'
# These checks require actual retained native/model bytes and CPU serving cells;
# synthesizing replacements would falsify their provenance. All other CPU tests
# run, including the same policy/lease/purge logic with explicit native stubs.
EXCLUSIONS = {
    'tests/verification/q10/test_image_api.py':
        'Requires the healthy pinned native image worker even for non-generating quote/admission cases.',
    'tests/verification/q15/test_native_text.py':
        'Requires the healthy pinned Qwen worker/tokenizer even for admission and host-loss cases.',
    'tests/verification/q20/test_pretrained_release.py':
        'Requires the original evaluated adapter, tokenizer and signed warm CPU releases outside Git.',
    'tests/verification/q22/test_native_artifact_evidence.py':
        'Requires the five original retained GPU-generated audio/video files outside Git.',
}
DESELECTIONS = [
    'tests/verification/q26/test_rights_and_imports.py::' + name
    for name in (
        'test_pending_source_withdrawal_masks_history_idempotent_retry_and_new_admission_before_file_consumer',
        'test_deleted_account_dependency_is_blocked_even_before_registry_retry',
        'test_admission_rechecks_withdrawal_of_the_accepted_release_after_catalog_promotion',
        'test_registry_failure_keeps_tombstone_and_database_retry_without_exposing_exception_text',
    )
]
LIVE_PROFILE_DESELECTIONS = [
    'tests/verification/q17/test_live_research.py::test_catalog_keeps_live_external_transfer_explicit_and_quote_copies_terms',
    'tests/verification/q17/test_live_research.py::test_workspace_file_and_unsupported_options_are_rejected_before_live_dispatch',
]
PUBLIC_JOURNEYS = [
    'tests/verification/q13/test_editor.py',
    'tests/verification/q16/test_commerce_ledger.py::test_full_refund_then_canonical_reversal_restores_only_unconsumed_original_credits',
]
PORT_DEFAULTS = {'POSTGRES': 15432, 'TEMPORAL': 17233, 'S3': 15900,
                 'API': 18080, 'S3_API': 18081, 'WEB': 15173}
SYSTEM_ENV_FIELDS = {'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','TZ',
                     'TMPDIR','TMP','TEMP','LD_LIBRARY_PATH','TERM','CI',
                     'PLAYWRIGHT_BROWSERS_PATH','RUNNER_TEMP','RUNNER_TOOL_CACHE'}
APPLICATION_PORTS = {5173,7233,8000,8001,8233,55432,59000}


def port_settings(environ):
    result = {}
    for name, default in PORT_DEFAULTS.items():
        raw = str(environ.get('TULSHE_CI_' + name + '_PORT', default))
        if not raw.isdigit() or not 1024 <= int(raw) <= 65535:
            raise ValueError('CI ports must be unprivileged decimal TCP ports')
        result[name] = int(raw)
        if result[name] in APPLICATION_PORTS:
            raise ValueError('CI cannot bind a configured application port')
    if len(set(result.values())) != len(result):
        raise ValueError('CI service ports must be distinct')
    return result


def environment(base, ports, project):
    # Do not inherit local serving/provider flags, credentials or service paths.
    result = {key: value for key, value in base.items() if key in SYSTEM_ENV_FIELDS}
    result.update({f'TULSHE_CI_{name}_PORT': str(value) for name, value in ports.items()})
    database = f"postgresql://tulshe:tulshe_ci_only@127.0.0.1:{ports['POSTGRES']}/tulshe_ci"
    api = f"http://127.0.0.1:{ports['API']}"
    s3 = f"http://127.0.0.1:{ports['S3']}"
    result.update(DATABASE_URL=database, TULSHE_VERIFY_DATABASE_URL=database,
        TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(RUNTIME / 'data'),
        TULSHE_API_URL=api, TULSHE_S3_API_URL=f"http://127.0.0.1:{ports['S3_API']}",
        TULSHE_TEMPORAL_ADDRESS=f"127.0.0.1:{ports['TEMPORAL']}",
        TULSHE_VERIFY_TEMPORAL_ADDRESS=f"127.0.0.1:{ports['TEMPORAL']}",
        TEMPORAL_ADDRESS=f"127.0.0.1:{ports['TEMPORAL']}",
        TULSHE_WEB_ORIGIN=f"http://localhost:{ports['WEB']}",
        TULSHE_CRYPTO_KEYRING_FILE=str(RUNTIME / 'object-keyring.json'),
        TULSHE_OPERATIONS_TOKEN_FILE=str(RUNTIME / 'operations.token'),
        TULSHE_LINEAGE_ROOT=str(RUNTIME / 'lineage'),
        TULSHE_TRAINED_REGISTRY=str(RUNTIME / 'public-registry'),
        TULSHE_DECODE_MODE='host', TULSHE_DECODE_RUNTIME_FILE=str(ROOT / '.data/decode-runtime.json'),
        TULSHE_DECODE_TMPDIR=f'/dev/shm/tulshe-ci-decode-{project}',
        TULSHE_PLAINTEXT_TMPDIR=f'/dev/shm/tulshe-ci-plain-{project}',
        S3_ENDPOINT_URL=s3, S3_PUBLIC_ENDPOINT_URL=s3, S3_BUCKET='tulshe-ci',
        AWS_ACCESS_KEY_ID='tulshe_dev', AWS_SECRET_ACCESS_KEY='tulshe_dev_storage_only',
        AWS_DEFAULT_REGION='us-east-1', TULSHE_CI_PROJECT=project,
        TULSHE_VERIFY_TEMPORAL_LONGJOBS='1',
        NVIDIA_VISIBLE_DEVICES='void', CUDA_VISIBLE_DEVICES='',
        PATH=str(ROOT / '.tools/ffmpeg-7.0.2-amd64-static') + os.pathsep +
             str(ROOT / '.venv/bin') + os.pathsep + base.get('PATH', ''))
    return result


def pytest_arguments():
    return [*[f'--ignore={name}' for name in EXCLUSIONS],
            *[f'--deselect={name}' for name in [*DESELECTIONS,*LIVE_PROFILE_DESELECTIONS]]]


def python_command(*,junit=REPORTS/'python.xml'):
    return [sys.executable,'-m','pytest','-q','tests','services','ml','infra','contracts/checks',
        *pytest_arguments(),'--ignore='+PUBLIC_JOURNEYS[0],'--deselect='+PUBLIC_JOURNEYS[1],
        *(['--junitxml='+str(junit)] if junit is not None else [])]


def assert_configured_custody(config, env):
    if config.DATABASE_URL != env['DATABASE_URL'] or config.DATA_ROOT != RUNTIME / 'data' or config.ROOT != ROOT:
        raise ValueError('Application configuration was imported before the isolated CI environment')


def database_test_environment(config, env):
    # Opt in to isolated-schema push tests only after the application DSN/root
    # custody check. These tests use a fake transport, never APNs/FCM services.
    assert_configured_custody(config, env)
    return {**env, 'PUSH_TEST_DATABASE_URL': env['DATABASE_URL']}


def configure_process_environment(env):
    os.environ.clear()
    os.environ.update(env)


def source_snapshot():
    names=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode().split('\0')
    result={}
    for name in sorted(set(names)-{''}):
        path=ROOT/name
        if path.is_symlink():raw=os.readlink(path).encode()
        elif path.is_file():raw=path.read_bytes()
        else:continue
        result[name]=hashlib.sha256(raw).hexdigest()
    return result


def wait_dependencies():
    from temporalio.client import Client
    from services.api.object_store import S3Store
    async def temporal():
        started=time.monotonic()
        while True:
            try:
                await asyncio.wait_for(Client.connect(os.environ['TEMPORAL_ADDRESS']),timeout=3)
                return
            except Exception:
                if time.monotonic()-started>90:raise TimeoutError('CI Temporal readiness deadline')
                await asyncio.sleep(.2)
    asyncio.run(temporal())
    started=time.monotonic()
    while True:
        try:
            store=S3Store();store.ensure_bucket();key='ci-readiness-'+secrets.token_hex(8)
            store.client.put_object(Bucket=store.bucket,Key=key,Body=b'CPU CI readiness')
            response=store.client.get_object(Bucket=store.bucket,Key=key)
            try:
                if response['Body'].read()!=b'CPU CI readiness':raise ValueError('CI S3 readiness bytes differ')
            finally:response['Body'].close();store.delete(key)
            return
        except Exception:
            if time.monotonic()-started>90:raise TimeoutError('CI S3 readiness deadline')
            time.sleep(.2)


def run(args, env, name, *, cwd=ROOT, timeout=1800, graceful_timeout=False):
    print('CI step: ' + name, flush=True)
    path = REPORTS / (name + '.log')
    with path.open('w') as stream:
        if graceful_timeout:
            # The isolated campaign owns child process groups and a schema.
            # Let its finally block clean them up before a forced timeout.
            result = subprocess.Popen(args, cwd=cwd, env=env, stdout=stream,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
            try: result.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                result.send_signal(signal.SIGINT)
                try: result.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    result.kill(); result.wait(timeout=10)
                raise
        else:
            result = subprocess.run(args, cwd=cwd, env=env, stdout=stream,
                                    stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        print(path.read_text(errors='replace')[-16000:], flush=True)
        raise RuntimeError(f'CI step failed: {name} (exit {result.returncode})')
    return {'name': name, 'exit_code': 0, 'log_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def _confirm_browser_cleanup(receipt, env, schema_pattern, port_names):
    import psycopg
    schema = receipt['schema']
    if not isinstance(schema,str) or not re.fullmatch(schema_pattern,schema):
        raise ValueError('Unexpected browser campaign schema')
    ports = receipt['ports']
    if not isinstance(ports,dict) or set(ports)!=port_names or len(set(ports.values()))!=len(port_names):
        raise ValueError('Unexpected browser campaign ports')
    if any(type(port) is not int or not 1024<=port<=65535 or port in APPLICATION_PORTS for port in ports.values()):
        raise ValueError('Unexpected browser campaign port')
    with psycopg.connect(env['DATABASE_URL'],connect_timeout=5) as conn:
        if conn.execute('SELECT to_regnamespace(%s)',(schema,)).fetchone()[0] is not None:
            raise RuntimeError('Browser campaign schema still exists')
    for port in ports.values():
        with socket.socket() as stream:
            stream.settimeout(1)
            if stream.connect_ex(('127.0.0.1',port))==0:
                raise RuntimeError('Browser campaign listener still exists')
        with socket.socket() as stream:
            stream.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            stream.bind(('127.0.0.1',port))
    return {'schema_absent':True,'owned_ports_released':True}


def confirm_fixed_json_cleanup(receipt, env):
    return _confirm_browser_cleanup(receipt, env, r'qa_json_browser_[0-9a-f]{24}', {'api','web'})


def confirm_sglang_cleanup(receipt, env):
    return _confirm_browser_cleanup(receipt, env, r'qa_sglang_browser_[0-9a-f]{24}', {'api','web','engine'})


def confirm_execution_cleanup(receipt, env):
    return _confirm_browser_cleanup(receipt, env, r'qa_execution_browser_[0-9a-f]{24}', {'api','web'})


def confirm_outline_cleanup(receipt, env):
    return _confirm_browser_cleanup(receipt, env, r'qa_outline_browser_[0-9a-f]{24}', {'api','web'})


def confirm_mcp_sessions_cleanup(receipt, env):
    result=_confirm_browser_cleanup(receipt,env,r'qa_mcp_sessions_browser_[0-9a-f]{24}',{'api','web','gateway'})
    if any(receipt.get(key) is not True for key in ('gateway_shutdown_verified','owned_clients_reaped')):
        raise RuntimeError('MCP gateway or SDK clients did not shut down')
    return {**result,'gateway_shutdown_verified':True,'owned_clients_reaped':True}


def confirm_calculator_cleanup(receipt, env):
    address=calculator_temporal_address(env)
    result=_confirm_browser_cleanup(receipt, env, r'qa_calculator_browser_[0-9a-f]{24}', {'api','web'})
    async def verify_history():
        from temporalio.client import Client
        from temporalio.api.enums.v1 import EventType
        client=await Client.connect(address)
        for row in receipt['canonical']['temporal']['workflows']:
            handle=client.get_workflow_handle(row['workflow_id'])
            description=await handle.describe()
            if description.close_time is None or description.status.name!='COMPLETED' or description.run_id!=row['run_id']:
                raise RuntimeError('Calculator workflow did not close as recorded')
            history=await handle.fetch_history()
            chunks=[event.SerializeToString(deterministic=True) for event in history.events]
            raw=b''.join(len(chunk).to_bytes(8,'big')+chunk for chunk in chunks)
            activities=[event.activity_task_scheduled_event_attributes.activity_type.name for event in history.events
                if event.event_type==EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED]
            observed={'history_sha256':hashlib.sha256(raw).hexdigest(),'history_event_count':len(history.events),
                'recovery_timer_count':sum(event.event_type==EventType.EVENT_TYPE_TIMER_STARTED for event in history.events),
                'execution_activity_count':activities.count('execute_existing_job'),
                'finalization_activity_count':activities.count('finalize_calculator_job')}
            if any(row.get(key)!=value for key,value in observed.items()):
                raise RuntimeError('Calculator workflow history differs from recorded proof')
    asyncio.run(asyncio.wait_for(verify_history(),timeout=30))
    return {**result,'temporal_workflows_closed':True,'temporal_history_independently_verified':True}


def _fixed_json_result(receipt):
    checks=receipt.get('checks',[])
    if len(checks)!=5 or any(check.get('passed') is not True for check in checks):
        raise RuntimeError('Fixed JSON campaign acceptance checks failed')
    canonical=receipt.get('canonical',{})
    if any(canonical.get(key)!=value for key,value in {'held_credits':0,'result_events':1,'token_events':0,
            'fixture_calls':3,'fixture_returns':3,'native_calls':0,'external_commands':0}.items()):
        raise RuntimeError('Fixed JSON campaign publication or synthetic boundary failed')


def _sglang_result(receipt):
    from collections import Counter
    checks=receipt.get('checks',[])
    if len(checks)<7 or any(check.get('passed') is not True for check in checks):
        raise RuntimeError('SGLang campaign acceptance checks failed')
    canonical=receipt.get('canonical',{})
    expected={'held_credits':0,'total_charge':40,'engine_requests':7,'forbidden_http':0,
              'external_commands':0,'interactive_requests':0,'research_profile_only':True,
              'json_token_events':0}
    if any(type(canonical.get(key)) is not type(value) or canonical[key]!=value for key,value in expected.items()):
        raise RuntimeError('SGLang campaign synthetic/private-profile boundary failed')
    jobs=canonical.get('jobs',[])
    if len(jobs)!=7 or Counter(job.get('state') for job in jobs)!={'completed':2,'partial':1,'cancelled':2,'failed':2}:
        raise RuntimeError('SGLang campaign outcomes changed')
    for job in jobs:
        expected_charge=20 if job['state']=='completed' else 0
        if (type(job.get('charged_credits')) is not int or job['charged_credits']!=expected_charge
                or type(job.get('released_credits')) is not int or job['released_credits']!=20-expected_charge):
            raise RuntimeError('SGLang campaign settlement changed')


def fixed_json_browser(env, config):
    return _verified_browser_campaign(env,config,name='fixed-json-browser',directory='fixed-json',
        script='fixed_json',validate_result=_fixed_json_result,confirm_cleanup=confirm_fixed_json_cleanup)


def sglang_browser(env, config):
    return _verified_browser_campaign(env,config,name='sglang-browser',directory='public-sglang',
        script='public_sglang',validate_result=_sglang_result,confirm_cleanup=confirm_sglang_cleanup)


def _execution_result(receipt):
    checks=receipt.get('checks',[])
    if len(checks)<10 or any(check.get('passed') is not True for check in checks):
        raise RuntimeError('Execution lease campaign acceptance checks failed')
    canonical=receipt.get('canonical',{})
    expected={'jobs':7,'completed_jobs':7,'charged_credits':140,'held_credits':0,
        'execution_leases':7,'closed_execution_leases':7,'open_execution_leases':0,
        'report_actions':1,'completed_report_actions':1,'snapshot_rows':6,
        'snapshot_unchanged_after_new_job':True,'credits_unchanged_by_reporting':True,
        'kernel_gpu_seconds':None,'actual_fiat_usd':None,'rate_statuses':['not_applicable'],
        'external_commands':0,'external_http':0,'model_starts':0,'gpu_calls':0}
    if any(key not in canonical or type(canonical[key]) is not type(value) or canonical[key]!=value for key,value in expected.items()):
        raise RuntimeError('Execution lease campaign accounting or CPU boundary failed')


def execution_browser(env, config):
    return _verified_browser_campaign(env,config,name='execution-leases-browser',directory='execution-leases',
        script='execution_leases',validate_result=_execution_result,confirm_cleanup=confirm_execution_cleanup)


def _outline_result(receipt):
    from collections import Counter
    checks=receipt.get('checks',[])
    if len(checks)<12 or any(check.get('passed') is not True for check in checks):
        raise RuntimeError('Outline JSON campaign acceptance checks failed')
    canonical=receipt.get('canonical',{})
    expected={'total_charge':80,'total_released':60,'held_credits':0,'structured_token_events':0,
        'structured_result_events':3,'result_events':4,'native_calls':0,'provider_calls':0,
        'external_http':0,'external_commands':0,'gpu_calls':0,'model_starts':0}
    if any(key not in canonical or type(canonical[key]) is not type(value) or canonical[key]!=value for key,value in expected.items()):
        raise RuntimeError('Outline JSON campaign accounting or CPU boundary failed')
    jobs=canonical.get('jobs',[])
    if not isinstance(jobs,list) or any(not isinstance(job,dict) or not isinstance(job.get('id'),str) or not job['id'] for job in jobs):
        raise RuntimeError('Outline JSON campaign job identities are missing')
    if len({job['id'] for job in jobs})!=len(jobs):raise RuntimeError('Outline JSON campaign duplicated a job')
    outcomes=Counter((job.get('preset_id'),job.get('state')) for job in jobs)
    if len(jobs)!=7 or outcomes!={('answer-json-v1','completed'):2,('outline-json-v1','completed'):1,
            ('outline-json-v1','cancelled'):1,('outline-json-v1','failed'):2,('plain','completed'):1}:
        raise RuntimeError('Outline JSON campaign per-preset outcomes changed')
    for job in jobs:
        charge=20 if job['state']=='completed' else 0
        if (type(job.get('charged_credits')) is not int or job['charged_credits']!=charge
                or type(job.get('released_credits')) is not int or job['released_credits']!=20-charge):
            raise RuntimeError('Outline JSON campaign settlement changed')
        if job['state']!='completed' and ('result' not in job or job.get('output_text')!='' or job['result'] is not None):
            raise RuntimeError('Outline JSON campaign exposed an undeliverable fragment')


def outline_browser(env, config):
    return _verified_browser_campaign(env,config,name='outline-json-browser',directory='outline-json',
        script='outline_json',validate_result=_outline_result,confirm_cleanup=confirm_outline_cleanup)


def _calculator_result(receipt):
    from collections import Counter
    from fractions import Fraction
    checks=receipt.get('checks',[])
    if len(checks)<17 or any(check.get('passed') is not True for check in checks):
        raise RuntimeError('Calculator campaign acceptance checks failed')
    canonical=receipt.get('canonical',{})
    expected={'total_charge':40,'total_released':100,'held_credits':0,'token_events':0,'result_events':2,
        'inference_intents':7,'settlements':7,'fixture_model_calls':10,'model_phase_rows':10,
        'native_calls':0,'provider_calls':0,'external_http':0,'external_commands':0,'gpu_calls':0,'model_starts':0}
    if any(key not in canonical or type(canonical[key]) is not type(value) or canonical[key]!=value for key,value in expected.items()):
        raise RuntimeError('Calculator campaign accounting or CPU boundary failed')
    jobs=canonical.get('jobs',[])
    if not isinstance(jobs,list) or len(jobs)!=7 or any(not isinstance(job,dict) or not isinstance(job.get('id'),str) or not job['id'] for job in jobs):
        raise RuntimeError('Calculator campaign job identities are missing')
    if len({job['id'] for job in jobs})!=7 or Counter((job.get('preset_id'),job.get('state')) for job in jobs)!={
            ('calculator-v1','completed'):2,('calculator-v1','cancelled'):1,('calculator-v1','failed'):4}:
        raise RuntimeError('Calculator campaign outcomes changed')
    temporal=canonical.get('temporal',{})
    if any(type(temporal.get(key)) is not type(value) or temporal[key]!=value for key,value in
            {'used':True,'workflow_count':7,'closed_workflow_count':7,'open_workflow_count':0}.items()):
        raise RuntimeError('Calculator campaign must use seven closed real Temporal workflows')
    workflows=temporal.get('workflows',[])
    if (not isinstance(workflows,list) or len(workflows)!=7
            or {row.get('job_id') for row in workflows}!={job['id'] for job in jobs}
            or len({row.get('run_id') for row in workflows})!=7):
        raise RuntimeError('Calculator workflow identities are missing or duplicated')
    for row in workflows:
        if (row.get('workflow_id')!='tulshe-'+row['job_id'] or row.get('status')!='COMPLETED' or row.get('closed') is not True
                or not isinstance(row.get('run_id'),str) or not re.fullmatch(r'[a-f0-9-]{36}',row['run_id'])
                or not isinstance(row.get('history_sha256'),str) or not re.fullmatch(r'[a-f0-9]{64}',row['history_sha256'])
                or any(type(row.get(key)) is not int or row[key]<minimum for key,minimum in
                    [('recovery_timer_count',0),('execution_activity_count',1),('finalization_activity_count',0),('history_event_count',1)])):
            raise RuntimeError('Calculator workflow history proof is invalid')
    for key,minimum in [('recovery_timer_count',1),('execution_activity_count',8)]:
        if type(temporal.get(key)) is not int or temporal[key]<minimum or temporal[key]!=sum(row[key] for row in workflows):
            raise RuntimeError('Calculator durable recovery timer/activity evidence is missing')
    for job in jobs:
        charge=20 if job['state']=='completed' else 0
        if any(type(job.get(key)) is not int or job[key]!=value for key,value in [('charged_credits',charge),('released_credits',20-charge)]):
            raise RuntimeError('Calculator campaign settlement changed')
        if job['state']!='completed':
            if 'result' not in job or job['result'] is not None or job.get('output_text')!='':
                raise RuntimeError('Calculator campaign exposed an intermediate result')
            continue
        result=job.get('result') or {};tool=result.get('tool_result') or {};args=tool.get('arguments') or {};value=tool.get('result') or {}
        if (set(tool)!={'preset_id','tool_name','tool_schema_sha256','tool_profile_sha256','arguments','result'}
                or tool.get('preset_id')!='calculator-v1' or tool.get('tool_name')!='calculate_integer_v1'
                or tool.get('tool_schema_sha256')!='cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944'
                or not re.fullmatch(r'[a-f0-9]{64}',str(job.get('tool_profile_sha256','')))
                or tool.get('tool_profile_sha256')!=job['tool_profile_sha256'] or set(args)!={'operation','left','right'}
                or set(value)!={'numerator','denominator'}):
            raise RuntimeError('Calculator campaign receipt binding failed')
        left,right=args['left'],args['right'];operation=args['operation']
        if any(type(x) is not int or abs(x)>1000000000 for x in [left,right]) or operation not in ['add','subtract','multiply','divide']:
            raise RuntimeError('Calculator campaign arguments are invalid')
        if operation=='divide' and right==0:raise RuntimeError('Calculator campaign divided by zero')
        exact={'add':lambda:Fraction(left+right),'subtract':lambda:Fraction(left-right),
            'multiply':lambda:Fraction(left*right),'divide':lambda:Fraction(left,right)}[operation]()
        if value!={'numerator':str(exact.numerator),'denominator':str(exact.denominator)}:
            raise RuntimeError('Calculator campaign arithmetic or canonical result failed')
        answer=result.get('text')
        if not isinstance(answer,str) or not answer.strip() or len(answer)>4096 or job.get('output_text')!=answer:
            raise RuntimeError('Calculator campaign final answer is incomplete')


def calculator_browser(env, config):
    calculator_temporal_address(env)
    return _verified_browser_campaign(env,config,name='calculator-browser',directory='calculator-tools',
        script='calculator_tools',validate_result=_calculator_result,confirm_cleanup=confirm_calculator_cleanup)


def calculator_temporal_address(env):
    address=env.get('TULSHE_VERIFY_TEMPORAL_ADDRESS')
    match=re.fullmatch(r'127\.0\.0\.1:([0-9]{1,5})',address or '') if isinstance(address,str) else None
    if (not match or not 1024<=int(match[1])<=65535 or int(match[1]) in APPLICATION_PORTS
            or env.get('TULSHE_TEMPORAL_ADDRESS')!=address or env.get('TEMPORAL_ADDRESS')!=address):
        raise ValueError('Calculator verification requires the explicit owned Temporal address; application Temporal is forbidden')
    return address


def mcp_sessions_browser(env, config):
    from tools.ci.mcp_sessions import validate
    return _verified_browser_campaign(env,config,name='mcp-sessions-browser',directory='mcp-sessions',
        script='mcp_sessions',validate_result=validate,confirm_cleanup=confirm_mcp_sessions_cleanup)


def _verified_browser_campaign(env, config, *, name, directory, script, validate_result, confirm_cleanup):
    assert_configured_custody(config,env)
    if env.get('TULSHE_VERIFY_DATABASE_URL')!=env['DATABASE_URL']:
        raise ValueError(f'{name} must use the guarded CI database')
    folder=ROOT/'artifacts/verification'/directory
    original=set(folder.glob('browser-*.json'))
    before=source_snapshot()
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    failure=None;step=None
    try:
        step=run([sys.executable,f'tests/verification/{script}/browser.py','run'],env,
            name,timeout=300,graceful_timeout=True)
    except BaseException as error:failure=error
    new=set(folder.glob('browser-*.json'))-original
    if len(new)!=1:
        # No receipt means no authority to adopt a schema/PID. Fail explicitly;
        # never infer cleanup or inspect/kill unrelated application processes.
        (REPORTS/(name+'.json')).write_text(json.dumps({'passed':False,
            'ci_validation':{'passed':False,'owned_cleanup_verified':False,
                'error_class':'MissingOrAmbiguousCampaignReceipt','new_receipt_count':len(new)}} ,indent=2)+'\n')
        raise RuntimeError(f'{name} campaign must produce exactly one new receipt') from failure
    path=new.pop()
    if path.is_symlink() or not re.fullmatch(r'browser-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}\.json',path.name):
        raise RuntimeError(f'Unexpected {name} campaign receipt') from failure
    raw=path.read_bytes();target=REPORTS/(name+'.json')
    target.write_bytes(raw)
    # This is the one artifact created by this invocation, already preserved in
    # the uploaded report directory. Historical source receipts remain intact.
    path.unlink()
    receipt=json.loads(raw)
    validation={'passed':False,'original_receipt_sha256':hashlib.sha256(raw).hexdigest()}
    receipt['ci_validation']=validation
    try:
        if receipt.get('source_commit')!=commit or receipt.get('source_before')!=before or receipt.get('source_after')!=before:
            raise RuntimeError(f'{name} campaign source custody failed')
        # Capture the exact invocation's diagnostic files even when Chromium or
        # fixture cleanup failed. Never adopt arbitrary private application data.
        from tools.ci.browser_diagnostics import capture
        validation['diagnostics']=capture(ROOT,REPORTS,receipt,script=script,name=name,
            stamp=path.stem.removeprefix('browser-'))
        if any(receipt.get(key) is not True for key in ('passed','disposable_schema_removed','owned_processes_stopped','source_unchanged')):
            raise RuntimeError(f'{name} campaign or owned cleanup failed')
        if receipt.get('main_application_rows_modified') is not False or receipt.get('browser_exit_code')!=0:
            raise RuntimeError(f'{name} campaign isolation failed')
        if receipt.get('browser_stats')!={'expected':1,'unexpected':0,'skipped':0,'flaky':0}:
            raise RuntimeError(f'{name} Chromium journey did not pass completely')
        validate_result(receipt)
        validation.update(confirm_cleanup(receipt,env))
        if failure is not None:raise failure
        validation['passed']=True
    except BaseException as error:
        validation['error_class']=type(error).__name__
        raise
    finally:target.write_text(json.dumps(receipt,indent=2)+'\n')
    return {**step,'receipt_sha256':hashlib.sha256(target.read_bytes()).hexdigest()}


def browser_checks(env, config, *, no_browser):
    if no_browser:return
    browser_env=browser_actor(env)
    yield run(['npx','playwright','test','--config','playwright.ci.config.ts'],
              browser_env,'browser',cwd=ROOT/'apps/web',timeout=300)
    yield fixed_json_browser(env,config)
    yield sglang_browser(env,config)
    yield execution_browser(env,config)
    yield outline_browser(env,config)
    yield calculator_browser(env,config)
    yield mcp_sessions_browser(env,config)


def compose(env, *args):
    project = env['TULSHE_CI_PROJECT']
    if not re.fullmatch(r'tulshe-ci-[a-z0-9-]{1,60}', project):
        raise ValueError('Only a uniquely named CI Docker project is allowed')
    return [str(ROOT / 'tools/compose'), '-p', project, '-f', str(ROOT / 'infra/ci.compose.yaml'), *args]


def cleanup_dependencies(env, report):
    if not report['passed']:
        try:report['steps'].append(run(compose(env,'logs','--no-color'),env,'dependency-logs',timeout=30))
        except Exception as diagnostic:report['diagnostic_error_class']=type(diagnostic).__name__
    try:
        report['steps'].append(run(compose(env,'down','--volumes','--remove-orphans','--timeout','10'),env,'cleanup',timeout=120))
        report['docker_cleanup']=True
    except Exception as error:
        report['passed']=False;report['cleanup_error_class']=type(error).__name__


def browser_actor(env):
    from services.api.db import transaction
    from services.api.billing import grant
    suffix=secrets.token_hex(12);user='ci_browser_'+suffix;workspace='ci_workspace_'+suffix
    with transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'CI browser',true)",(user,user+'@example.test'))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'CI browser','creator')",(workspace,))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
        grant(conn,workspace,'allowance',100,'ci-browser-fixture-'+suffix)
    return {**env,'TULSHE_CI_BROWSER_USER':user,'TULSHE_CI_BROWSER_WORKSPACE':workspace}


def check_clean_checkout(ports, project):
    if (ROOT / '.data/runtime-env.json').exists() or any((ROOT/name).is_symlink()
            for name in ('.data','.venv','.tools','apps/web/node_modules')):
        raise ValueError('Use a clean checkout; never run CI over the configured app or its shared venv')
    for value in ports.values():
        with socket.socket() as stream:
            stream.bind(('127.0.0.1', value))
    for kind, label in [('container', 'com.docker.compose.project'),
                        ('network', 'com.docker.compose.project'),
                        ('volume', 'com.docker.compose.project')]:
        args = ['docker', kind, 'ls', '-q', '--filter', f'label={label}={project}']
        if kind == 'container': args.insert(3, '-a')
        if subprocess.check_output(args, text=True).strip():
            raise ValueError('CI refuses to adopt or remove an existing Docker project')


@contextmanager
def services(env, ports):
    processes = []; logs = []
    try:
        definitions = [
            ('api', ['-m', 'uvicorn', 'services.api.main:app', '--host', '127.0.0.1', '--port', str(ports['API']), '--no-access-log'], {}),
            ('api-s3', ['-m', 'uvicorn', 'services.api.main:app', '--host', '127.0.0.1', '--port', str(ports['S3_API']), '--no-access-log'], {'TULSHE_STORAGE_BACKEND': 's3'}),
            ('temporal-worker', ['-m', 'services.worker_control.temporal_worker', 'worker', '--queue', 'interactive'], {}),
        ]
        for name, args, extra in definitions:
            log = (REPORTS / (name + '.log')).open('w'); logs.append(log)
            process = subprocess.Popen([str(ROOT / '.venv/bin/python'), *args], cwd=ROOT,
                env={**env, **extra}, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
        import httpx
        started = time.monotonic()
        with httpx.Client(timeout=2, trust_env=False) as client:
            for name in ('API', 'S3_API'):
                while True:
                    if any(process.poll() is not None for process in processes):
                        raise RuntimeError('An owned CI service exited before readiness')
                    try:
                        if client.get(f'http://127.0.0.1:{ports[name]}/healthz').status_code == 200: break
                    except httpx.HTTPError: pass
                    if time.monotonic() - started > 90: raise TimeoutError('CI API readiness deadline')
                    time.sleep(.2)
        yield processes
    finally:
        for process in reversed(processes):
            if process.poll() is None: os.killpg(process.pid, signal.SIGTERM)
        for process in reversed(processes):
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=5)
        for log in logs: log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser', action='store_true', help='Local focused validation only; hosted workflow always runs Chromium')
    args = parser.parse_args()
    ports = port_settings(os.environ)
    project = os.getenv('TULSHE_CI_PROJECT', 'tulshe-ci-local-' + secrets.token_hex(6))
    env = environment(os.environ, ports, project)
    # Install the isolated DSN before *any* application import; config is an
    # import-time snapshot and must never observe the host's default database.
    configure_process_environment(env)
    check_clean_checkout(ports, project)
    from services.api import config
    env = database_test_environment(config, env)
    REPORTS.mkdir(parents=True, exist_ok=True); RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    from services.api.crypto import create_keyring
    create_keyring(RUNTIME / 'object-keyring.json')
    (RUNTIME / 'operations.token').write_text(secrets.token_urlsafe(48))
    (RUNTIME / 'operations.token').chmod(0o600)
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'passed': False,
        'candidate_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'scope': 'Hosted CPU, real disposable PostgreSQL/Temporal/S3, offline decoder and browser; no GPU/model/vendor activation.',
        'excluded_model_fixture_files': EXCLUSIONS, 'excluded_live_registry_cases': DESELECTIONS,
        'excluded_live_source_profile_cases':LIVE_PROFILE_DESELECTIONS,
        'separately_executed_public_journeys':PUBLIC_JOURNEYS,
        'gpu_qualification': 'not_run', 'native_clients': 'not_run', 'steps': [], 'docker_cleanup': False}
    before=source_snapshot()
    report['source_before_sha256']=before
    report['runtime_custody']={'configuration_root':str(config.ROOT),'data_root':str(config.DATA_ROOT),
        'postgres_port':ports['POSTGRES'],'isolated_configuration_asserted_before_db_calls':True}
    created = False
    try:
        created = True
        report['steps'].append(run(compose(env, 'up', '-d', '--wait', '--wait-timeout', '120'), env, 'dependencies', timeout=300))
        # Some CLI images have no Docker HEALTHCHECK. Bind/readiness checks and
        # the real Temporal client below prove their services are usable.
        wait_dependencies()
        from services.api.seed import seed
        seed()
        with services(env, ports) as processes:
            report['steps'].append(run([sys.executable, 'tools/contracts.py', '--check', '--validate'], env, 'contracts'))
            report['steps'].append(run(python_command(),env,'python',timeout=2400))
            counts = ET.parse(REPORTS / 'python.xml').getroot()
            report['python_suites'] = [dict(suite.attrib) for suite in counts.iter('testsuite')]
            report['steps'].append(run(['npm', 'run', 'build'], env, 'web-build', cwd=ROOT / 'apps/web'))
            report['steps'].append(run(['npm', 'test', '--', '--run'], env, 'web-unit', cwd=ROOT / 'apps/web'))
            report['steps'].append(run([sys.executable, 'contracts/checks/migrations.py', '--output', str(REPORTS / 'migrations.json')], env, 'migrations'))
            report['steps'].append(run(['make', 'requirements-check'], env, 'requirements'))
            # Public render/consumption journeys need live fixture dispatchers;
            # earlier ledger/fencing tests intentionally control dispatch alone.
            for queue in ('encoding','research','interactive'):
                with (REPORTS / (queue+'-worker.log')).open('w') as log:
                    worker = subprocess.Popen([sys.executable,'-m','services.api.worker','--queue',queue],
                        cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,
                        stderr=subprocess.STDOUT,start_new_session=True)
                processes.append(worker)
            report['steps'].append(run([sys.executable,'-m','pytest','-q',*PUBLIC_JOURNEYS,
                '--junitxml='+str(REPORTS/'public-journeys.xml')],env,'public-journeys',timeout=600))
            report['public_journey_suites']=[dict(suite.attrib) for suite in ET.parse(REPORTS/'public-journeys.xml').getroot().iter('testsuite')]
            report['steps'].extend(browser_checks(env,config,no_browser=args.no_browser))
        report['passed'] = True
    except BaseException as error:
        report['error_class'] = type(error).__name__
        raise
    finally:
        if created:
            cleanup_dependencies(env,report)
        report['completed_at'] = datetime.now(timezone.utc).isoformat()
        after=source_snapshot()
        report['source_after_sha256']=after
        report['source_unchanged']=before==after
        if before!=after:report['passed']=False
        (REPORTS / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
        if not report['docker_cleanup']: raise RuntimeError('Owned CI Docker cleanup failed')
        if before!=after:raise RuntimeError('CI source changed during verification')
    print(json.dumps({'passed': report['passed'], 'report': str(REPORTS / 'result.json')}))


if __name__ == '__main__': main()
