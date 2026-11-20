"""Fresh dated real-service Q0; preserve history and restore owned dispatchers."""
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
GENERIC=['worker','worker-media','worker-image','worker-short-media','worker-long-media',
         'worker-research','worker-provider','worker-encoding']


def snapshot():
    names=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().split('\0')
    prefixes=('services/','ml/','apps/web/src/','infra/gpu/','sdk/','contracts/')
    return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
            for name in names if name.startswith(prefixes) and (ROOT/name).is_file()}


def main():
    environment=os.environ.copy()
    environment.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    os.environ.update(environment)
    from services.api import config
    from services.api.db import transaction
    with transaction() as conn:
        if conn.execute("SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n']:
            raise RuntimeError('Finish active jobs before controlled fixture dispatch.')
    environment.update(TULSHE_API_URL='http://127.0.0.1:8000',
                       TULSHE_S3_API_URL='http://127.0.0.1:8001',
                       TULSHE_TEMPORAL_ADDRESS='127.0.0.1:7233',
                       TULSHE_VERIFY_DATABASE_URL=config.DATABASE_URL)
    spec=importlib.util.spec_from_file_location('q0_owned_services',ROOT/'tools/dev-services.py')
    manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
    running=[name for name in GENERIC if manager.alive(manager.record(name))]
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output=ROOT/'artifacts/verification/recursive-20261120'/('q0-'+stamp)
    output.mkdir(parents=True,exist_ok=False)
    log=ROOT/'.data/recursive-20261120'/('q0-'+stamp+'.log')
    before=snapshot();(output/'source-before.json').write_text(json.dumps(before,indent=2)+'\n')
    command=[sys.executable,'-m','pytest','tests/verification/q0','-q',f'--junitxml={output/"junit.xml"}']
    started=time.monotonic();restored=False;exit_code=None
    try:
        for name in running:manager.stop(name)
        with log.open('w') as stream:
            result=subprocess.run(command,cwd=ROOT,env=environment,stdout=stream,stderr=subprocess.STDOUT,timeout=600)
        exit_code=result.returncode
    finally:
        for name in running:manager.start(name)
        restored=all(manager.alive(manager.record(name)) for name in running)
        after=snapshot();(output/'source-after.json').write_text(json.dumps(after,indent=2)+'\n')
        changed=[name for name in sorted(set(before)|set(after)) if before.get(name)!=after.get(name)]
        report={'candidate_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                'scope':'Fresh actual main API/PostgreSQL/Temporal/S3 CPU fixture Q0; no GPU model calls or native control changes.',
                'collector_path':str(Path(__file__).relative_to(ROOT)),
                'collector_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'command':['pytest','tests/verification/q0','-q','--junitxml=<this folder>/junit.xml'],
                'started_at':stamp,'elapsed_seconds':round(time.monotonic()-started,3),'exit_code':exit_code,
                'generic_workers_paused_for_controlled_dispatch':running,'generic_workers_restored':restored,
                'runtime_source_changed_during_run':changed,'log':str(log.relative_to(ROOT)),
                'log_sha256':hashlib.sha256(log.read_bytes()).hexdigest() if log.exists() else None}
        (output/'run.json').write_text(json.dumps(report,indent=2)+'\n')
    passed=exit_code==0 and restored and not changed
    print(json.dumps({'passed':passed,'output':str(output.relative_to(ROOT)),'exit_code':exit_code,'workers_restored':restored}))
    if not passed:raise SystemExit(1)


if __name__=='__main__':main()
