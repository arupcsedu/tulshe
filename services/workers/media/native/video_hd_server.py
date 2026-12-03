"""Private CPU-only native HD wrapper using the durable one-submit media store."""
import argparse
import os
from pathlib import Path
from .video720_server import Store, create_app, owner_lock
from .video_hd import CAPABILITY_720, PROFILES, profile
from .validation import MediaError


def _serve():
    import uvicorn
    from services.workers.isolated_entrypoint import private_token, THREAD_ENV
    from services.workers.gpu_device import fenced
    from services.asset_processing.client import readiness
    from .video_hd_engine import NativeVideoHDGenerator
    os.environ.update(THREAD_ENV)
    if os.environ.get('TULSHE_MEDIA_GPU_LOCK') != '/shared/gpu4.lock' or fenced('/shared/gpu4.lock'):
        raise MediaError('GPU_DEVICE_FENCED', 'The exact healthy shared GPU boundary is required')
    if os.environ.get('TULSHE_DECODE_MODE') != 'broker' or readiness().get('ready') is not True:
        raise MediaError('DECODE_UNAVAILABLE', 'The isolated decoder broker must be ready')
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-path', required=True)
    parser.add_argument('--capability-id', choices=list(PROFILES), default=CAPABILITY_720)
    parser.add_argument('--root', required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args(); p = profile(args.capability_id)
    if args.root != '/runtime/attempts' or args.port != p['port']:
        raise ValueError('Exact private native HD server scope is required')
    root = Path(args.root); owner = owner_lock(root)
    try:
        generator = NativeVideoHDGenerator(args.base_path, os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'], args.capability_id)
        token = private_token(os.environ['TULSHE_VIDEO_HD_TOKEN_FILE'])
        uvicorn.run(create_app(generator, root, token, owner=owner), host='0.0.0.0', port=args.port,
                    access_log=False, log_level='warning')
    finally:
        owner.close()


if __name__ == '__main__':
    _serve()
