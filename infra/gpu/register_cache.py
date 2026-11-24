"""Explicit operator opt-in for an already qualified, running private cell."""
import argparse,hashlib,json,time
from pathlib import Path
from services.workers.text_cache import configured,digest,require_cache_device
from infra.gpu import cache_window

def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--launch-record',type=Path,required=True);parser.add_argument('--proof',type=Path,required=True);parser.add_argument('--workspace-id',required=True);parser.add_argument('--ttl-seconds',type=int,default=900);parser.add_argument('--run',action='store_true');args=parser.parse_args(argv)
    if not args.run:raise SystemExit('Explicit --run is required to expose a qualified workspace cache profile')
    if not 60<=args.ttl_seconds<=3600:raise ValueError('Cache profile TTL must be between60 and3600 seconds')
    if args.launch_record.is_symlink() or not args.launch_record.is_file() or args.launch_record.stat().st_size>1048576:raise ValueError('Launch record must be a bounded regular private file')
    record=json.loads(args.launch_record.read_text());cfg=record['config'];folder=Path(record['folder'])
    if cfg['workspace_namespace']!=args.workspace_id:raise ValueError('A cache cell cannot be rebound to another workspace')
    if record.get('gpu')!=0:raise ValueError('Current dedicated text caches require physical GPU0')
    require_cache_device(record.get('gpu'))
    if args.proof.is_symlink() or not args.proof.is_file() or args.proof.stat().st_size>1048576:raise ValueError('A bounded regular cache proof is required')
    proof=json.loads(args.proof.read_text())
    physical={'device':0,'policy':'exclusive-drained-gpu0-lifetime-v2','wrapper_sha256':hashlib.sha256((cache_window.controller.ROOT/'services/workers/text_cache_entrypoint.py').read_bytes()).hexdigest()}
    if record.get('gpu')!=0 or record.get('physical_device_policy')!=physical['policy'] or record.get('physical_wrapper_sha256')!=physical['wrapper_sha256'] or proof.get('physical_profile')!=physical:raise ValueError('A fresh GPU0 cache proof must bind the current physical wrapper')
    cache_window.runtime_environment()
    cfg={**cfg,'auxiliary_container_ids':record.get('auxiliary_container_ids',[])}
    with cache_window.controller.exclusive():
        docker=cache_window.controller.Docker()
        try:
            row=cache_window.attest(docker,record['container_id'],record,primary=True)
            if row is None or row['State']['Running'] is not True:raise ValueError('The dedicated cache is not running')
            for ident in record.get('auxiliary_container_ids',[]):
                row=cache_window.attest(docker,ident,record,primary=False)
                if row is None or row['State']['Running'] is not True:raise ValueError('The dedicated tokenizer is not running')
            value=configured().register(cfg,cell_id=cfg['deployment_cell_id'],workspace_id=args.workspace_id,service_token_file=folder/'inference.token',control_token_file=folder/'control.token',container_id=record['container_id'],proof_path=args.proof,expires_at=time.time()+args.ttl_seconds)
        finally:docker.client.close()
    manifest=value['cache_profile']['manifest'];result={'workspace_id':args.workspace_id,'deployment_cell_id':manifest['cell_id'],'cache_profile_id':manifest['profile_id'],'cache_profile_digest':digest(value['cache_profile']),'expires_at':manifest['expires_at'],'cache_qualified':True,'quality_qualified':False,'production_slo_qualified':False};print(json.dumps(result));return result
if __name__=='__main__':main()
