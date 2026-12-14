#!/usr/bin/env python3
"""Explicit disposable CPU verification; never uses the application database."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TESTS = ['test_chats_owned.py', 'test_operations.py', 'test_safety_auto_publication.py',
         'test_safety_recovery.py', 'test_chat_access.py', 'test_chat_jobs_owned.py',
         'test_chat_privacy_derivatives.py', 'test_chat_lineage_retention.py',
         'test_video_planning_owned.py', 'test_video_planning_dependencies_owned.py',
         'test_video_planning_budget_repair_owned.py', 'test_reference_copy_owned.py']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path, help='New private evidence directory.')
    parser.add_argument('--smoke', action='store_true', help='Run the ten chat lifecycle cases only.')
    args = parser.parse_args()
    os.umask(0o077)
    area = args.output_dir.absolute()
    area.mkdir(mode=0o700, parents=True, exist_ok=False)
    if area.resolve() != area:
        raise ValueError('Use a real directory without symlink components.')
    spec = importlib.util.spec_from_file_location('owned_chat_pg', ROOT/'tests/verification/owned_postgres.py')
    custody = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(custody)
    with custody.owned_postgres(area/'database') as (dsn, receipt):
        env = {k:v for k,v in os.environ.items() if not k.startswith(('PG', 'TULSHE_', 'CUDA_', 'NVIDIA_'))
               and k != 'DATABASE_URL'}
        env.update(DATABASE_URL=dsn, TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(area/'runtime'),
                   PYTHONPATH=str(ROOT), CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void')
        names = TESTS[:1] if args.smoke else TESTS
        command = [sys.executable, '-m', 'pytest', '-q',
                   *['services/api/'+name for name in names], '--junitxml='+str(area/'tests.xml')]
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=600)
        for name, data in [('stdout', result.stdout), ('stderr', result.stderr)]:
            (area/name).write_bytes(data)
    proof = {'return_code': result.returncode, 'scope': 'owned CPU PostgreSQL; synthetic outputs',
             'main_database_touched': False, 'GPUs_exposed': False, 'tests': names,
             'owned_resources_removed': all(receipt[key] for key in ('container_removed', 'volume_removed', 'network_removed')),
             'evidence_sha256': {name:hashlib.sha256((area/name).read_bytes()).hexdigest()
                                for name in ('stdout', 'stderr', 'tests.xml', 'database/custody.json')}}
    (area/'proof.json').write_text(json.dumps(proof, indent=2)+'\n')
    print(json.dumps(proof))
    return result.returncode


if __name__ == '__main__':
    raise SystemExit(main())
