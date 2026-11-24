"""Explicit operator opt-in for an already qualified, running private cell."""
import argparse,json,time
from pathlib import Path
from services.workers.text_cache import configured,digest,require_cache_device

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--launch-record',type=Path,required=True);parser.add_argument('--proof',type=Path,required=True);parser.add_argument('--workspace-id',required=True);parser.add_argument('--ttl-seconds',type=int,default=900);parser.add_argument('--run',action='store_true');args=parser.parse_args(argv)
    if not args.run:raise SystemExit('Explicit --run is required to expose a qualified workspace cache profile')
    if not 60<=args.ttl_seconds<=3600:raise ValueError('Cache profile TTL must be between60 and3600 seconds')
    if args.launch_record.is_symlink() or not args.launch_record.is_file() or args.launch_record.stat().st_size>1048576:raise ValueError('Launch record must be a bounded regular private file')
    record=json.loads(args.launch_record.read_text());cfg=record['config'];folder=Path(record['folder'])
    if cfg['workspace_namespace']!=args.workspace_id:raise ValueError('A cache cell cannot be rebound to another workspace')
    require_cache_device(record.get('gpu'))
    cfg={**cfg,'auxiliary_container_ids':record.get('auxiliary_container_ids',[])}
    value=configured().register(cfg,cell_id=cfg['deployment_cell_id'],workspace_id=args.workspace_id,service_token_file=folder/'inference.token',control_token_file=folder/'control.token',container_id=record['container_id'],proof_path=args.proof,expires_at=time.time()+args.ttl_seconds)
    manifest=value['cache_profile']['manifest'];result={'workspace_id':args.workspace_id,'deployment_cell_id':manifest['cell_id'],'cache_profile_id':manifest['profile_id'],'cache_profile_digest':digest(value['cache_profile']),'expires_at':manifest['expires_at'],'cache_qualified':True,'quality_qualified':False,'production_slo_qualified':False};print(json.dumps(result));return result
if __name__=='__main__':main()
