"""Launch only this isolated CPU cell; existing API/GPU workers are untouched."""
import argparse,json,os,secrets,socket,subprocess,sys,time
from pathlib import Path
from .pins import IMAGE
from .client import status

ROOT=Path(__file__).resolve().parents[3]
def launch(cache='/raid/arup/.cache/tulshe-models',*,restart=False):
 run=ROOT/'.data/retrieval-runtime';run.mkdir(parents=True,exist_ok=True)
 token=ROOT/'.data/retrieval-runtime.token'
 if not token.exists():
  fd=os.open(token,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(40))
 network='tulshe-retrieval-private';name='tulshe-retrieval-cpu'
 if subprocess.run(['docker','network','inspect',network],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode:subprocess.run(['docker','network','create','--internal',network],check=True,stdout=subprocess.DEVNULL)
 existing=subprocess.run(['docker','inspect','--format','{{.State.Running}}',name],capture_output=True,text=True)
 if existing.returncode==0 and (restart or existing.stdout.strip()!='true'):
  subprocess.run(['docker','rm','-f',name],check=True,stdout=subprocess.DEVNULL);existing=None
 if existing is None or existing.returncode:
  cmd=['docker','run','-d','--name',name,'--network',network,'--cpus','4','--memory','16g','--pids-limit','128','--read-only','--tmpfs','/tmp:rw,size=1g','--user',f'{os.getuid()}:{os.getgid()}']
  for key,value in {'USER':'tulshe-retrieval','LOGNAME':'tulshe-retrieval','HOME':'/tmp/home','HF_HOME':'/tmp/hf','TORCH_HOME':'/tmp/torch','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void','PYTHONPATH':'/workspace','TOKENIZERS_PARALLELISM':'false','OPENBLAS_NUM_THREADS':'4','OMP_NUM_THREADS':'4','MKL_NUM_THREADS':'4','NUMEXPR_NUM_THREADS':'4'}.items():cmd+=['-e',key+'='+value]
  for src,dst in [(Path(__file__).resolve().parent,'/workspace/services/workers/retrieval'),(Path(cache)/'Qwen3-Embedding-0.6B','/models/embedding'),(Path(cache)/'Qwen3-Reranker-0.6B','/models/reranker'),(Path(cache)/'whisper-tiny.en','/models/asr'),(token,'/service-token')]:cmd+=['-v',str(src.resolve())+':'+dst+':ro']
  cmd+=['-w','/workspace','--entrypoint','/usr/bin/python3',IMAGE,'-m','services.workers.retrieval.server','--embedding','/models/embedding','--reranker','/models/reranker','--asr','/models/asr','--token-file','/service-token','--port','18120']
  subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
 inspected=json.loads(subprocess.run(['docker','inspect',name],capture_output=True,text=True,check=True).stdout)[0]
 address=inspected['NetworkSettings']['Networks'][network]['IPAddress']
 subnet=json.loads(subprocess.run(['docker','network','inspect',network],capture_output=True,text=True,check=True).stdout)[0]['IPAM']['Config'][0]['Subnet']
 with socket.socket() as probe:proxy_exists=probe.connect_ex(('127.0.0.1',18120))==0
 if not proxy_exists:
  with (run/'proxy.log').open('ab') as output:child=subprocess.Popen([sys.executable,'-m','services.workers.retrieval.forward','--address',address,'--subnet',subnet,'--port','18120'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=output,stderr=output,start_new_session=True)
  (run/'proxy.pid').write_text(str(child.pid))
 for _ in range(200):
  info=status()
  if info:return info
  time.sleep(.2)
 raise RuntimeError('The owned retrieval cell did not become healthy; inspect its bounded private startup log')
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--cache',default='/raid/arup/.cache/tulshe-models');p.add_argument('--restart',action='store_true');a=p.parse_args();print(json.dumps(launch(a.cache,restart=a.restart),indent=2))
