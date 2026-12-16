"""Opt-in actual-main browser check. Never starts services, grants credits or retries generation.

The coordinator must deploy and qualify the exact native release first. Raw
receipts, intent journals, signed media URLs and downloads stay under .data.
The coordinator separately decodes the saved MP4 and audits the canonical ledger.
"""
from __future__ import annotations
import argparse,json,os,re,secrets,subprocess
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
PRIVATE=ROOT/'.data/video-dimensions-main-canary'

def write(path,value):
    path.write_text(json.dumps(value,indent=2)+'\n');path.chmod(0o600)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run',action='store_true')
    mode.add_argument('--smoke',action='store_true',help='Read-only format controls; no chat, plan, quote or job creation.')
    mode.add_argument('--observe-only',type=Path,help='Observe the retained job without repeating planning, approval, quote or job POSTs.')
    parser.add_argument('--expected-image');parser.add_argument('--expected-checkpoint');parser.add_argument('--expected-adapter')
    parser.add_argument('--expected-release',default='ltx25-formats-49b093a3-v2')
    args=parser.parse_args();os.umask(0o077)
    PRIVATE.mkdir(parents=True,exist_ok=True,mode=0o700)
    if args.observe_only:
        folder=args.observe_only.resolve()
        if folder.parent!=PRIVATE.resolve() or args.observe_only.is_symlink():parser.error('Choose an exact retained private canary folder.')
        state=json.loads((folder/'state.json').read_text())
        if not state.get('job_id'):parser.error('An acknowledged original job is required; recover uncertain admission manually without resubmission.')
    else:
        if not re.fullmatch(r'sha256:[a-f0-9]{64}',args.expected_image or ''):parser.error('Supply the deployed --expected-image pin.')
        if any(not re.fullmatch(r'[a-f0-9]{64}',value or '')for value in(args.expected_checkpoint,args.expected_adapter)):parser.error('Supply exact --expected-checkpoint and --expected-adapter pins.')
        if args.expected_release!='ltx25-formats-49b093a3-v2':parser.error('This canary only accepts the reviewed v2 LTX release.')
        if args.run:
            for prior in PRIVATE.glob('*/state.json'):
                previous=json.loads(prior.read_text())
                if previous.get('planning_intent') or previous.get('generation_intent'):parser.error('An original paid intent exists. Use observation; never repeat generation or planning.')
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
        folder=PRIVATE/stamp;folder.mkdir(mode=0o700)
        write(folder/'state.json',{'schema_version':'video-dimensions-main-canary-v1','stamp':stamp,
            'expected_release':args.expected_release,'expected_image':args.expected_image,
            'expected_checkpoint':args.expected_checkpoint,'expected_adapter':args.expected_adapter,
            'input_fixture':str(ROOT/'tests/verification/video_dimensions/input.json'),
            'download_path':str(folder/'download.mp4'),'max_planning_credits':120,'max_video_credits':225,
            'max_total_credits':345,'no_credit_grants':True,'generation_retries':0})
    # A process-level exclusive claim prevents two runners from racing the same
    # state. The persisted paid intent also blocks a later fresh run.
    lock=PRIVATE/'runner.lock'
    try:fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:parser.error('A canary runner is already claimed. Inspect its process and original state; do not start another.')
    os.write(fd,json.dumps({'pid':os.getpid(),'run_folder':str(folder)}).encode());os.close(fd)
    try:
        index=ROOT/'apps/web/node_modules/@playwright/test/index.mjs'
        config=folder/'playwright.mjs'
        config.write_text('import {defineConfig} from '+json.dumps(str(index))+';export default defineConfig('+json.dumps({
            'testDir':str(Path(__file__).parent),'testMatch':'main_canary.spec.ts','workers':1,'retries':0,'timeout':1800000,
            'reporter':[['json',{'outputFile':str(folder/'playwright-results.json')}]],'outputDir':str(folder/'playwright-output'),
            'use':{'trace':'off','screenshot':'off','video':'off'},'projects':[{'name':'chromium','use':{'browserName':'chromium'}}]})+');\n')
        env={**os.environ,'TULSHE_VIDEO_DIMENSIONS_MAIN_CANARY':'1','TULSHE_VIDEO_DIMENSIONS_CANARY_STATE':str(folder/'state.json'),
            'TULSHE_VIDEO_DIMENSIONS_OBSERVE_ONLY':'1'if args.observe_only else'0',
            'TULSHE_VIDEO_DIMENSIONS_SMOKE_ONLY':'1'if args.smoke else'0','PLAYWRIGHT_NO_COPY_PROMPT':'1'}
        with(folder/'runner.log').open('w')as log:
            result=subprocess.run([str(ROOT/'.tools/node-v22.23.5-linux-x64/bin/node'),str(ROOT/'apps/web/node_modules/@playwright/test/cli.js'),
                'test','--config',str(config)],cwd=ROOT/'apps/web',env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1860)
        state=json.loads((folder/'state.json').read_text())
        print(json.dumps({'passed':result.returncode==0,'state_path':str((folder/'state.json').relative_to(ROOT)),
            'job_id':state.get('job_id'),'browser_complete':state.get('browser_passed',False),'read_only_smoke':args.smoke,
            'canonical_decode_and_ledger_audit_required':not args.smoke}))
        raise SystemExit(result.returncode)
    finally:lock.unlink(missing_ok=True)

if __name__=='__main__':main()
