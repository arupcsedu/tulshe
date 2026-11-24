"""Source-bound independent API campaign using explicit disposable PostgreSQL."""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from tests.verification.gpu_deployment_web.browser import snapshot


def owned_schemas(dsn):
    import psycopg
    with psycopg.connect(dsn) as conn:
        return {row[0] for row in conn.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'qa_calculator_%'")}


def run():
    os.umask(0o077)
    from psycopg.conninfo import conninfo_to_dict
    dsn=os.environ['TULSHE_VERIFY_DATABASE_URL']
    assert conninfo_to_dict(dsn).get('host') in {'localhost','127.0.0.1'}
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    folder=ROOT/'.data/calculator-api'/stamp;folder.mkdir(parents=True,mode=0o700)
    before=snapshot();schemas=owned_schemas(dsn)
    result={'schema_version':'1.0.0','passed':False,'started_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Independent real PG/API/TextClient and owned Temporal server with injected vLLM/SGLang HTTP, exact Fraction reference and encrypted two-phase calculator checkpoints; no native qualification.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_before':before,'main_application_rows_modified':False,'gpu_calls':0,'model_starts':0,'provider_calls':0}
    xml=folder/'pytest.xml';log=folder/'pytest.log'
    failure=None;process=None
    try:
        with log.open('w') as stream:
            process=subprocess.Popen([sys.executable,'-m','pytest','-q','tests/verification/calculator_tools/test_protocol.py','tests/verification/calculator_tools/test_api.py','tests/verification/calculator_tools/test_temporal.py','--junitxml='+str(xml)],
                cwd=ROOT,env=os.environ.copy(),stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            try:process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                process.send_signal(signal.SIGINT)
                try:process.wait(timeout=60)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)
                raise
    except BaseException as exc:
        failure=type(exc).__name__
        if process and process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=60)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=10)
    result['exit_code']=process.returncode if process else None
    if failure:result['error_class']=failure
    if xml.exists():
        suites=ET.parse(xml).getroot().findall('testsuite')
        result['counts']={name:sum(int(suite.attrib.get(name,'0')) for suite in suites) for name in ['tests','failures','errors','skipped']}
        result['passed_tests']=result['counts']['tests']-sum(result['counts'][name] for name in ['failures','errors','skipped'])
        result['junit_sha256']=hashlib.sha256(xml.read_bytes()).hexdigest()
    result['log_sha256']=hashlib.sha256(log.read_bytes()).hexdigest()
    result['owned_schema_cleanup_verified']=owned_schemas(dsn)==schemas
    after=snapshot();result.update(source_after=after,source_unchanged=before==after,
        private_logs=str(folder),completed_at=datetime.now(timezone.utc).isoformat())
    result['passed']=(failure is None and result['exit_code']==0 and result.get('passed_tests',0)>0
        and result.get('counts',{}).get('skipped')==0 and result['owned_schema_cleanup_verified'] and before==after)
    out=ROOT/'artifacts/verification/calculator-tools';out.mkdir(parents=True,exist_ok=True)
    target=out/('api-'+stamp+'.json');target.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':result['passed'],'output':str(target),'counts':result.get('counts'),'private_logs':str(folder)}))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':run()
