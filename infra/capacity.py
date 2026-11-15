"""Compute planning floors from measured success-unit input, without claiming SLOs."""
import argparse
import json
from decimal import Decimal,ROUND_CEILING

def estimate(arrivals_per_hour,gpu_seconds,utilization,success_yield,hourly_rate):
    a,t,u,y,r=map(lambda x:Decimal(str(x)),(arrivals_per_hour,gpu_seconds,utilization,success_yield,hourly_rate))
    if a<0 or t<=0 or not 0<u<=1 or not 0<y<=1 or r<0:raise ValueError("Invalid capacity inputs")
    floor=int((a*t/(3600*u*y)).to_integral_value(rounding=ROUND_CEILING))
    return {"throughput_gpu_floor":floor,"one_gpu_loss_floor":floor+1,"gpu_cost_per_success_usd":str(r*t/(3600*u*y)),"inputs":{"arrivals_per_hour":str(a),"gpu_seconds":str(t),"utilization":str(u),"success_yield":str(y),"hourly_rate_usd":str(r)},"qualification":"Planning calculation only; queue-tail SLO, failover, quality, fleet mix and overflow require measured runs."}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--arrivals-per-hour",required=True);p.add_argument("--gpu-seconds",required=True);p.add_argument("--utilization",required=True);p.add_argument("--success-yield",required=True);p.add_argument("--hourly-rate",required=True)
    args=p.parse_args();print(json.dumps(estimate(args.arrivals_per_hour,args.gpu_seconds,args.utilization,args.success_yield,args.hourly_rate),indent=2))
