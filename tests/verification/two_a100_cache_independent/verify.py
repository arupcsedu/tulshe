"""Run the focused independent CPU packet and bind immutable source hashes."""
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[3]
SOURCES=['infra/gpu/qualify_cache.py','infra/gpu/cache_window.py','infra/gpu/cache_proof.py',
         'infra/gpu/register_cache.py','infra/gpu/two_a100.py','infra/gpu/launch_policy.py',
         'services/workers/text_cache_entrypoint.py','services/workers/text_cache.py',
         'services/workers/text_cache_runtime.py','services/workers/gpu_policy.py',
         'docs/dev/runbooks/dedicated-text-cache.md']


def hashes():return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCES}


def main():
    os.umask(0o077)
    before=hashes();started=datetime.now(timezone.utc).isoformat()
    xml=ROOT/'.data/cache-independent-final.xml';log=ROOT/'.data/cache-independent-final.log'
    command=[str(ROOT/'.venv/bin/python'),'-m','pytest','-q',str(Path(__file__).parent),
             '--junitxml='+str(xml)]
    with log.open('w') as output:process=subprocess.run(command,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT)
    after=hashes();suite=ET.parse(xml).getroot().find('testsuite')
    result={'schema_version':'1.0.0','observed_at_utc':started,
        'scope':'Independent fake Docker, CPU, temporary source bytes/permissions and SQLite only. No actual GPU, nvidia-smi, Docker mutation, generation, paid service or main PostgreSQL writes.',
        'passed':process.returncode==0 and before==after,'exit_code':process.returncode,
        'tests':int(suite.attrib['tests']),'failures':int(suite.attrib['failures']),
        'errors':int(suite.attrib['errors']),'skipped':int(suite.attrib['skipped']),'seconds':float(suite.attrib['time']),
        'command':'.venv/bin/python -m pytest -q tests/verification/two_a100_cache_independent --junitxml=.data/cache-independent-final.xml',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'source_before':before,'source_after':after,'source_unchanged':before==after,
        'test_source_sha256':{str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in Path(__file__).parent.glob('*.py')},
        'private_xml_sha256':hashlib.sha256(xml.read_bytes()).hexdigest(),
        'private_log_sha256':hashlib.sha256(log.read_bytes()).hexdigest(),
        'case_names':[case.attrib['name'] for case in suite.findall('testcase')],
        'resolved_review_findings':['Candidate Docker name checks occur before healthy-peer eviction.',
            'A lost successful DELETE acknowledgement reconciles exact absence without repeating deletion.',
            'Unreadable retained fault directories fail closed for cache provisioning and ordinary cold activation.'],
        'initial_reproduction':'artifacts/verification/two-a100-cache/independent-finding-fault-directory.json',
        'ownership_scope':'A renamed original exact ID with matching private owner/image/device remains owned. A different or unowned replacement using the old name is never destroyed. Cleanup after original absence does not drain or poison a later canonical GPU0 runtime.',
        'live_cache_qualification':False,'real_model_or_gpu_calls':0,'main_database_modified':False}
    target=ROOT/'artifacts/verification/two-a100-cache/independent-final.json'
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'output':str(target.relative_to(ROOT)),'passed':result['passed'],'tests':result['tests'],
                      'failures':result['failures'],'errors':result['errors'],'source_unchanged':result['source_unchanged']}))
    raise SystemExit(process.returncode or int(before!=after))


if __name__=='__main__':main()
