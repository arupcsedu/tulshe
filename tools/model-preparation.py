#!/usr/bin/env python3
"""Run only the preparation consumer/inventory command in the trusted main env."""
import json,os,stat,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def environment(path):
    path=Path(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb')as stream:
        before=os.fstat(stream.fileno())
        if path.resolve()!=path or not stat.S_ISREG(before.st_mode)or before.st_uid!=os.getuid()or before.st_nlink!=1 or stat.S_IMODE(before.st_mode)&0o077 or not 0<before.st_size<=262144:raise ValueError('Private main operator environment required')
        raw=stream.read(262145);after=os.fstat(stream.fileno());linked=path.lstat();fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')
        if tuple(getattr(before,k)for k in fields)!=tuple(getattr(after,k)for k in fields)or tuple(getattr(after,k)for k in fields)!=tuple(getattr(linked,k)for k in fields)or len(raw)!=before.st_size:raise ValueError('Main operator environment changed')
    value=json.loads(raw)
    if type(value)is not dict or any(type(k)is not str or type(v)is not str for k,v in value.items()):raise ValueError('String main operator settings required')
    return value
if __name__=='__main__':
    if os.getuid()==0:raise SystemExit('Use the existing nonroot deployment owner.')
    values=environment(ROOT/'.data/runtime-env.json');python=ROOT/'.venv/bin/python'
    os.chdir(ROOT);os.execve(python,[str(python),'-m','services.api.model_preparation_worker',*sys.argv[1:]],{**os.environ,**values})
