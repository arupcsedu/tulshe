"""Compatibility entry point for the isolated image runtime; no inference."""
import argparse,json
from infra.gpu.image_runtime import launch
from infra.gpu.launch_policy import require_device

def main(args):
 require_device(args.gpu)
 if args.gpu!=1:raise ValueError('This staging image worker is reserved for GPU1')
 print(json.dumps(launch(replace=getattr(args,'replace',False)),indent=2))

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--gpu',type=int,default=1);parser.add_argument('--replace',action='store_true');main(parser.parse_args())
