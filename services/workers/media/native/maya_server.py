"""Private CPU parent only; no upstream HTTP/voice-registration endpoints."""
import argparse
import os
from pathlib import Path

from . import maya


def main():
    # Set before NumPy/Torch/Maya imports in the disposable child as well.
    os.environ.update(OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
                      BLIS_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1', MAX_JOBS='2',
                      TORCHINDUCTOR_COMPILE_THREADS='1', TOKENIZERS_PARALLELISM='false',
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')
    maya.need(os.getenv('TULSHE_MEDIA_GPU_LOCK') == '/shared/gpu4.lock'
              and os.getenv('TULSHE_DECODE_MODE') == 'broker', 'PRIVATE_RUNTIME_REQUIRED')
    from services.asset_processing.client import readiness
    maya.need(readiness().get('ready') is True, 'DECODE_UNAVAILABLE')
    from .video720_server import create_app, owner_lock
    from .maya_engine import NativeMayaGenerator
    from services.workers.isolated_entrypoint import private_token
    import uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default='/runtime/attempts')
    parser.add_argument('--port', type=int, default=maya.PORT)
    args = parser.parse_args()
    maya.need(args.root == '/runtime/attempts' and args.port == maya.PORT, 'PRIVATE_RUNTIME_REQUIRED')
    owner = owner_lock(Path(args.root))
    try:
        generator = NativeMayaGenerator(os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'])
        token = private_token(os.environ['TULSHE_MAYA_TOKEN_FILE'])
        uvicorn.run(create_app(generator, args.root, token, owner=owner), host='0.0.0.0',
                    port=args.port, access_log=False, log_level='warning')
    finally:
        owner.close()


if __name__ == '__main__':
    main()
