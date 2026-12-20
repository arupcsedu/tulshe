"""Bounded local annotation-assisted score/study CLI; no media/model/DB access."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import stat

from ml.ltx_lab import grounded_scoring as scoring, scoring_study as study


def read_original(path, pin):
    path = Path(path).absolute()
    scoring.require(path.resolve() == path and type(pin) is str and scoring.SHA.fullmatch(pin), 'INPUT_PIN')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        scoring.require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
            and before.st_nlink == 1 and not before.st_mode & 0o077
            and 0 < before.st_size <= 32*1024**2, 'PRIVATE_BOUNDED_INPUT')
        raw = stream.read(before.st_size+1); after = os.fstat(stream.fileno())
        scoring.require(len(raw) == before.st_size and (before.st_dev,before.st_ino,before.st_size,
            before.st_mtime_ns,before.st_ctime_ns) == (after.st_dev,after.st_ino,after.st_size,
            after.st_mtime_ns,after.st_ctime_ns) and hashlib.sha256(raw).hexdigest() == pin, 'INPUT_CHANGED')
    def pairs(values):
        result = {}
        for key,value in values:
            scoring.require(key not in result, 'DUPLICATE_JSON_KEY'); result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('NONFINITE_JSON')))


def write_original(path, value):
    path = Path(path).absolute(); parent = path.parent
    scoring.require(parent.resolve() == parent and parent.is_dir()
        and parent.stat().st_uid == os.getuid() and not parent.stat().st_mode & 0o077, 'PRIVATE_OUTPUT_DIRECTORY')
    raw = scoring.packed(value)
    scoring.require(len(raw) <= 32*1024**2, 'OUTPUT_LIMIT')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    return hashlib.sha256(raw).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['score','assess'])
    parser.add_argument('--input', required=True); parser.add_argument('--expected-sha256', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    # Single-process, local CPU computation. No subprocess/provider/model path.
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    cpu = resource.getrlimit(resource.RLIMIT_CPU)
    soft = min(cpu[0],300) if cpu[0] != resource.RLIM_INFINITY else 300
    hard = min(cpu[1],301) if cpu[1] != resource.RLIM_INFINITY else 301
    resource.setrlimit(resource.RLIMIT_CPU, (min(soft,hard),hard))
    def expired(*_): raise TimeoutError('GROUNDED_SCORING_300_SECOND_BOUND')
    signal.signal(signal.SIGALRM, expired); signal.alarm(300)
    try:
        value = read_original(args.input,args.expected_sha256)
        if args.operation == 'score': result = scoring.evaluate(value)
        else:
            scoring.require(type(value) is dict and set(value) == {'plan','observations','predictions','references'}, 'STUDY_BUNDLE')
            result = study.assess(value['plan'],value['observations'],value['predictions'],value['references'])
        checksum = write_original(args.output,result)
        print(json.dumps({'output_sha256':checksum,'quality_qualified':False,'release_qualified':False,
                          'scientific_units_emitted':False,'production_registry_activated':False}))
    finally: signal.alarm(0)


if __name__ == '__main__': main()
