"""One isolated native LTX temporal stream; no prompt-bearing failure output."""
import gc
import json
import os
import runpy
import sys

from .conditioned_ltx import DIAGNOSTIC_PREFIX
from .conditioned_ltx_worker import safe_diagnostic
from .conditioned_native_runtime import configure_cpu_threads
from .story_ltx_binding import native_package_check, placement_environment
from .validation import MediaError


def run():
    if len(sys.argv) < 2 or sys.argv[1] not in {'ti2vid', 'a2vid'}:
        raise MediaError('UNSUPPORTED_PROFILE', 'An exact native LTX story entrypoint is required')
    mode = sys.argv.pop(1)
    placement_environment()
    configure_cpu_threads()
    native_package_check()
    import torch
    if (not torch.cuda.is_available() or torch.cuda.device_count() != 1
            or torch.cuda.get_device_capability(0) != (8, 0) or 'A100' not in torch.cuda.get_device_name(0)):
        raise MediaError('GPU_PROFILE_MISMATCH', 'LTX story requires one assigned namespace-visible A100')
    try:
        runpy.run_module('ltx_pipelines.a2vid_two_stage' if mode == 'a2vid' else 'ltx_pipelines.ti2vid_two_stages',
                         run_name='__main__')
    finally:
        gc.collect()
        if torch.cuda.is_initialized():
            torch.cuda.synchronize()
            torch.cuda.empty_cache()
            torch.cuda.synchronize()


def main():
    safe_fd = os.dup(2)
    try:
        with open(os.devnull, 'wb') as discard:
            os.dup2(discard.fileno(), 2)
        try:
            run()
            return 0
        except BaseException as error:
            os.write(safe_fd, b'\n' + DIAGNOSTIC_PREFIX + json.dumps(safe_diagnostic(error), separators=(',', ':')).encode() + b'\n')
            return 1
    finally:
        os.close(safe_fd)


if __name__ == '__main__':
    raise SystemExit(main())
