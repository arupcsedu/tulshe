"""Bounded read-only GPU4 device sampling; not per-process kernel attribution."""
from datetime import datetime, timezone
import argparse,json,signal,subprocess,time
from pathlib import Path

stopped=False
def stop(*_):
    global stopped
    stopped=True

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--seconds',type=int,default=1200);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    if not 1<=args.seconds<=3600:raise ValueError('A bounded sampling duration is required')
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    deadline=time.monotonic()+args.seconds
    with args.output.open('w') as out:
        while not stopped and time.monotonic()<deadline:
            r=subprocess.run(['nvidia-smi','-i','4','--query-gpu=uuid,memory.used,memory.free,utilization.gpu,power.draw','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=5)
            sample={'at':datetime.now(timezone.utc).isoformat(),'device_index':4,'sample_kind':'shared-device-total','exit_code':r.returncode}
            if r.returncode==0:
                uuid,used,free,utilization,power=[p.strip() for p in r.stdout.strip().split(',')]
                sample.update(gpu_uuid=uuid,memory_used_mib=float(used),memory_free_mib=float(free),utilization_percent=float(utilization),power_watts=None if power in {'[N/A]','N/A'} else float(power))
            out.write(json.dumps(sample)+'\n');out.flush();time.sleep(.5)

if __name__=='__main__':main()
