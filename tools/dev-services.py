#!/usr/bin/env python3
"""Detached local processes with explicit PID ownership and bounded shutdown."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/".data"/"run"
PY=ROOT/".venv"/"bin"/"python"
NODE=ROOT/".tools"/"node-v22.23.5-linux-x64"/"bin"
SERVICES={
    "api":([str(PY),"-m","uvicorn","services.api.main:app","--host","127.0.0.1","--port","8000","--no-access-log"],ROOT,{}),
    "api-s3":([str(PY),"-m","uvicorn","services.api.main:app","--host","127.0.0.1","--port","8001","--no-access-log"],ROOT,{"TULSHE_STORAGE_BACKEND":"s3"}),
    "worker":([str(PY),"-m","services.api.worker","--queue","interactive"],ROOT,{}),
    "worker-media":([str(PY),"-m","services.api.worker","--queue","media"],ROOT,{}),
    "worker-image":([str(PY),"-m","services.api.worker","--queue","image"],ROOT,{}),
    "worker-short-media":([str(PY),"-m","services.api.worker","--queue","short-media"],ROOT,{}),
    "worker-long-media":([str(PY),"-m","services.api.worker","--queue","long-media"],ROOT,{}),
    "worker-research":([str(PY),"-m","services.api.worker","--queue","research"],ROOT,{}),
    "worker-provider":([str(PY),"-m","services.api.worker","--queue","provider"],ROOT,{}),
    "worker-encoding":([str(PY),"-m","services.api.worker","--queue","encoding"],ROOT,{}),
    "model-preparation":([str(PY),"-m","services.api.model_preparation_worker","--watch"],ROOT,{}),
    "video-planning":([str(PY),"-m","services.api.video_planning_worker"],ROOT,{}),
    "model-lab":([str(PY),"-m","services.model_lab.worker"],ROOT,{}),
    "model-lab-campaign":([str(PY),"-m","services.model_lab.campaign_worker"],ROOT,{}),
    "model-lab-engineering":([str(PY),"-m","services.model_lab.bootstrap_worker"],ROOT,{}),
    "cleanup":([str(PY),"-m","services.api.cleanup","--watch"],ROOT,{}),
    "runtime-purge":([str(PY),"-m","services.api.runtime_cleanup_worker","--watch"],ROOT,{}),
    "admin-worker":([str(PY),"-m","services.api.admin"],ROOT,{}),
    "web":([str(NODE/"node"),"node_modules/vite/bin/vite.js","--host","127.0.0.1"],ROOT/"apps"/"web",{}),
    "temporal-interactive":([str(PY),"-m","services.worker_control.temporal_worker","worker","--queue","interactive"],ROOT,{}),
    "temporal-long-media":([str(PY),"-m","services.worker_control.temporal_worker","worker","--queue","long-media"],ROOT,{}),
    "temporal-native-relay":([str(PY),"-m","services.worker_control.temporal_worker","relay","--preassigned-only"],ROOT,{}),
}

def runtime_settings():
    runtime_file=ROOT/'.data'/'runtime-env.json'
    settings=json.loads(runtime_file.read_text()) if runtime_file.exists() else {}
    if not isinstance(settings,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in settings.items()):raise ValueError('Runtime environment must contain string settings')
    return settings

def enabled_services(settings):
    """Optional consumer follows the explicit current operator flag; it validates
    main DB/inventory authority itself before accepting any lifecycle work."""
    if not isinstance(settings,dict) or any(not isinstance(k,str) or not isinstance(v,str) for k,v in settings.items()):raise ValueError('Runtime environment must contain string settings')
    flags={'model-preparation':'TULSHE_MODEL_PREPARATION_ENABLED','model-lab':'TULSHE_MODEL_LAB_ENABLED',
           'model-lab-campaign':'TULSHE_MODEL_LAB_CAMPAIGN_ENABLED',
           'model-lab-engineering':'TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED'}
    return [name for name in SERVICES if name not in flags or settings.get(flags[name])=='1']

def record(name):
    try:return json.loads((RUN/f"{name}.json").read_text())
    except (OSError,ValueError):return None

def alive(row):
    if not row:return False
    try:
        fields=Path(f"/proc/{row['pid']}/stat").read_text().split()
        return fields[2]!="Z" and fields[21]==row["start_ticks"]
    except (OSError,KeyError):return False

def start(name):
    row=record(name)
    if alive(row):return row
    RUN.mkdir(parents=True,exist_ok=True)
    cmd,cwd,extra=SERVICES[name]
    runtime=runtime_settings()
    env={**os.environ,**runtime,**extra,"PATH":str(NODE)+":"+os.environ.get("PATH",""),"PYTHONUNBUFFERED":"1"}
    log=RUN/f"{name}.log"
    with log.open("ab") as output:
        child=subprocess.Popen(cmd,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
    time.sleep(.15)
    if child.poll() is not None:raise RuntimeError(f"{name} exited; inspect {log}")
    row={"pid":child.pid,"start_ticks":Path(f"/proc/{child.pid}/stat").read_text().split()[21],"command":cmd,"log":str(log)}
    (RUN/f"{name}.json").write_text(json.dumps(row,indent=2)+"\n")
    return row

def stop(name):
    row=record(name)
    if not alive(row):return
    os.killpg(row["pid"],signal.SIGTERM)
    for _ in range(100):
        if not alive(row):break
        time.sleep(.1)
    else:raise RuntimeError(f"{name} did not stop gracefully; its process was left intact")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=["start","stop","restart","status"]);p.add_argument("services",nargs="*",choices=list(SERVICES)+["all"])
    args=p.parse_args();names=args.services or ["api","worker","worker-media","worker-image","worker-short-media","worker-long-media","worker-research","worker-provider","worker-encoding","cleanup","runtime-purge","admin-worker","web"]
    if "all" in names:names=enabled_services(runtime_settings()) if args.action in {"start","restart"} else list(SERVICES)
    for name in names:
        if args.action in {"stop","restart"}:stop(name)
        if args.action in {"start","restart"}:start(name)
        row=record(name);print(json.dumps({"service":name,"running":alive(row),"pid":row["pid"] if alive(row) else None}))
