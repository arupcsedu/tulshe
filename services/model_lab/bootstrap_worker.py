"""Explicit engineering consumer; scientific campaigns use another worker.

Disabled unless TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED=1. Only original
pending rows can be claimed. This process never repairs, resumes or requeues an
interrupted grant. Each fixed executor owns its effects and terminal custody.
"""
import argparse
import importlib
import json
import os
import time

ENABLED_ENV = 'TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED'
MODULES = {'critical':'critical_bootstrap', 'comparison':'comparison_bootstrap',
    'qualification':'qualification_enrollment'}
KINDS = tuple(MODULES)


def enabled():
    return os.getenv(ENABLED_ENV) == '1'


def backend(kind):
    if kind not in KINDS:
        raise ValueError('ENGINEERING_BOOTSTRAP_KIND')
    return importlib.import_module('services.api.model_lab_'+MODULES[kind])


def executor(kind):
    if kind not in KINDS:
        raise ValueError('ENGINEERING_BOOTSTRAP_KIND')
    return importlib.import_module('services.model_lab.'+MODULES[kind])


def run_once(worker_id):
    if not enabled():
        raise ValueError('ENGINEERING_BOOTSTRAP_DISABLED')
    for kind in KINDS:
        # Resolve the fixed executor contract before consuming an original.
        # A missing import/export must never strand an already claimed row.
        execute = getattr(executor(kind), 'execute', None)
        if not callable(execute):
            raise ValueError('ENGINEERING_BOOTSTRAP_EXECUTOR_UNAVAILABLE')
        row = backend(kind).claim(worker_id)
        if row is None:
            continue
        # Executing this original row may fail. Never call claim again to
        # replace it, change its profile or make a second native attempt.
        execute(row)
        return {'kind':kind,'id':row['id'],'original_execution_returned':True}
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker-id', default=None)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args(argv)
    if not enabled():
        parser.exit(2, 'ENGINEERING_BOOTSTRAP_DISABLED\n')
    from services.api.db import uid
    worker_id = args.worker_id or uid('engineering_worker')
    while enabled():
        try:
            result = run_once(worker_id)
        except Exception:
            # Private executor evidence owns the diagnostic. Do not print
            # prompts, file paths, scanner payloads or credentials to stdout.
            print(json.dumps({'error':'ENGINEERING_BOOTSTRAP_ORIGINAL_FAILED','replacement_attempt_started':False}),flush=True)
            if args.once:
                return 1
            result = None
        if args.once:
            return 0
        if result is None:
            time.sleep(1)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
