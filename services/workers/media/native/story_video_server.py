"""Authenticated durable native video store; accepted attempts never replay."""
import argparse,json,os
from pathlib import Path
from . import story_video_spec as spec
from .story_video_runtime import StoryVideoGenerator
from .conditioned_server import create_app
from .conditioned_ltx_server import prune_abandoned_payloads

def main():
 import uvicorn
 parser=argparse.ArgumentParser();parser.add_argument('--profile-file',required=True);parser.add_argument('--root',required=True);parser.add_argument('--port',required=True,type=int);args=parser.parse_args()
 launch=json.loads(Path(args.profile_file).read_text());profile=spec.profile(launch['capability_id'])
 if args.port!=profile['port']:raise ValueError('exact_native_video_port_required')
 launch={**launch,'runtime_image_digest':os.environ['TULSHE_RUNTIME_IMAGE_DIGEST']}
 generator=StoryVideoGenerator(launch,root=Path(args.root)/'inputs')
 secret=Path(os.environ['TULSHE_STORY_TOKEN_FILE']).read_text().strip()
 app=create_app(generator,Path(args.root)/'attempts',secret);app.state.abandoned_payloads_removed=prune_abandoned_payloads(app.state.store)
 uvicorn.run(app,host='0.0.0.0',port=args.port,access_log=False,log_level='warning')

if __name__=='__main__':main()
