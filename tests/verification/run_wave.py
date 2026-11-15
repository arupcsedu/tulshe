"""Record a selected independent packet against its exact source candidate."""
import argparse,datetime,json,os,subprocess,sys,xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]

def main():
    parser=argparse.ArgumentParser();parser.add_argument('packet',choices=['q19','q20','q21','q22','q23','q24','q25','q26','q27','q28']);args=parser.parse_args()
    out=ROOT/'artifacts/verification'/args.packet;out.mkdir(parents=True,exist_ok=True)
    sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    dirty=bool(subprocess.check_output(['git','status','--porcelain','--','.',':!artifacts/verification'],cwd=ROOT,text=True).strip())
    command=[sys.executable,'-m','pytest','-q',f'tests/verification/{args.packet}',f'--junitxml={out/"junit.xml"}']
    start=datetime.datetime.now(datetime.timezone.utc);result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True)
    (out/'pytest.txt').write_text(result.stdout+result.stderr)
    suites=ET.parse(out/'junit.xml').getroot().findall('testsuite')
    totals={key:sum(int(suite.get(key,0)) for suite in suites) for key in ['tests','failures','errors','skipped']}
    report={'packet':args.packet.upper(),'candidate_sha':sha,'dirty_source':dirty,'started_utc':start.isoformat(),'command':command,'exit_code':result.returncode,'counts':totals,'environment':'Local PostgreSQL/CPU/GPU staging; per-test fixtures and opt-in flags identify actual calls.','live_native_opt_in':os.getenv('TULSHE_VERIFY_LIVE_NATIVE')=='1','live_research_opt_in':os.getenv('TULSHE_VERIFY_LIVE_RESEARCH')=='1','launch_qualified':False}
    (out/'run.json').write_text(json.dumps(report,indent=2)+'\n');print(result.stdout+result.stderr);print(json.dumps(report,indent=2));return result.returncode

if __name__=='__main__':raise SystemExit(main())
