#!/usr/bin/env python3
"""Run one local feature's reviewed API/browser campaigns on a fresh owned PG."""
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

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('feature',choices=['registered-json','research-sections','workspace-documents'])
    args=parser.parse_args()
    from tests.verification.owned_postgres import owned_postgres
    from tests.verification.account_export_envelope.support import ProcessSampler
    from tests.verification.cpu_http_model.support import stop
    os.umask(0o077)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(4)
    folder=ROOT/'.data'/args.feature/('coordinator-'+stamp)
    folder.mkdir(parents=True,exist_ok=False,mode=0o700)
    prefix='TULSHE_'+args.feature.replace('-','_').upper()
    module='tests.verification.'+args.feature.replace('-','_')+'.campaign'
    result={'passed':False,'feature':args.feature,'started_at':datetime.now(timezone.utc).isoformat(),
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'scope':'Owned local PostgreSQL/API/worker/browser; campaign receipts define model and corpus scope.',
        'phases':[]}
    try:
        with owned_postgres(folder/'postgres') as (dsn,_):
            env={key:value for key,value in os.environ.items() if key in {
                'HOME','USER','LOGNAME','PATH','LANG','LC_ALL','TZ','PLAYWRIGHT_BROWSERS_PATH'}}
            env.update(TULSHE_VERIFY_DATABASE_URL=dsn,DATABASE_URL=dsn,PYTHONDONTWRITEBYTECODE='1')
            if args.feature=='workspace-documents' and os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_DECODE_RUNTIME_FILE'):
                env['TULSHE_WORKSPACE_DOCUMENTS_DECODE_RUNTIME_FILE']=os.environ['TULSHE_WORKSPACE_DOCUMENTS_DECODE_RUNTIME_FILE']
            env[prefix+'_PG_RECEIPT']=str(folder/'postgres/custody.json')
            env[prefix+'_EXECUTION_RELEASE']='1'
            for phase in ('api','browser'):
                log=folder/(phase+'.log')
                command=[sys.executable,'-B','-m',module,phase]
                sampler=ProcessSampler();sampler.start();process=None
                try:
                    with log.open('w') as output:
                        process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=output,
                            stderr=subprocess.STDOUT,start_new_session=True)
                        sampler.add('campaign',process)
                        process.wait(timeout=700)
                    row={'phase':phase,'exit_code':process.returncode,'log':str(log),
                        'sha256':hashlib.sha256(log.read_bytes()).hexdigest()}
                finally:
                    if process is not None:stop(process)
                    sampler.close()
                    cleanup=sampler.cleanup_owned_descendants()
                row['owned_descendant_cleanup']=cleanup
                result['phases'].append(row)
                print(json.dumps(row),flush=True)
                if row['exit_code'] or cleanup['remaining_owned_pids']:break
            result['passed']=len(result['phases'])==2 and all(row['exit_code']==0 and not row['owned_descendant_cleanup']['remaining_owned_pids'] for row in result['phases'])
    except BaseException as error:
        result.update(passed=False,error_class=type(error).__name__)
    finally:
        receipt=folder/'postgres/custody.json'
        if receipt.exists():
            result['custody']=json.loads(receipt.read_text())
            result['passed']=bool(result['passed'] and all(result['custody'].get(key) is True for key in ('container_removed','volume_removed','network_removed')))
        result['completed_at']=datetime.now(timezone.utc).isoformat()
        (folder/'result.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'passed':result['passed'],'coordinator_result':str(folder/'result.json')}),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
