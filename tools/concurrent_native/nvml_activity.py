"""Explicit bounded NVML-only observation. Import starts no sampler or GPU work."""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,math,multiprocessing,os,re,signal,stat,time,uuid
from pathlib import Path
ENERGY_SHA='56fa3eb5aa51540e960247b7a0c0b87c731da1aa56f99166d5ccdb3cf441d74c'
MAX_SECONDS=1800
INTERVAL=.25
MAX_BYTES=64*1024**2
class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def packed(value):return(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def finite(value):return type(value)in(int,float)and math.isfinite(value)and value>=0
def config(value):
 keys={'schema_version','owner','clock_id','expected_devices','maximum_seconds','interval_seconds','gate_ttl_seconds'}
 need(type(value)is dict and set(value)==keys and value['schema_version']=='tulshe-concurrent-device-config-v1','CLOSED_DEVICE_CONFIG')
 need(type(value['owner'])is str and re.fullmatch('[a-f0-9]{32}',value['owner'])is not None and str(uuid.UUID(value['clock_id']))==value['clock_id'],'CONFIG_OWNER_CLOCK')
 devices=value['expected_devices'];need(type(devices)is dict and set(devices)=={'0','4'}and len(set(devices.values()))==2,'ONLY_PHYSICAL_0_AND_4')
 for device in devices.values():need(type(device)is str and device.startswith('GPU-')and 'GPU-'+str(uuid.UUID(device[4:]))==device,'EXACT_EXPECTED_UUID')
 need(value['maximum_seconds']==1800 and value['interval_seconds']==.25 and value['gate_ttl_seconds']==2,'FINITE_SAMPLING_BOUNDS');return value
def owned(path,maximum=65536):
 path=Path(path);s=path.lstat();need(path.is_absolute()and path.resolve()==path and stat.S_ISREG(s.st_mode)and s.st_uid==os.getuid()and s.st_nlink==1 and not s.st_mode&0o077 and 0<s.st_size<=maximum,'PRIVATE_CONFIG')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  raw=os.read(fd,maximum+1);a=os.fstat(fd);l=path.lstat();keys=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns');need(len(raw)==s.st_size and all(getattr(s,k)==getattr(a,k)==getattr(l,k)for k in keys),'CONFIG_CHANGED');return raw
 finally:os.close(fd)
def write_new(path,value):
 raw=packed(value);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  offset=0
  while offset<len(raw):offset+=os.write(fd,raw[offset:])
  os.fsync(fd)
 finally:os.close(fd)
 fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
def atomic(path,value):
 tmp=path.with_name(path.name+'.'+uuid.uuid4().hex);write_new(tmp,value);os.replace(tmp,path);fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
def boot():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
def _native_worker(connection):
 # The sole native library is NVML. No CUDA/Runtime/model API is imported.
 import ctypes as c
 library=None
 class Memory(c.Structure):_fields_=[('total',c.c_ulonglong),('free',c.c_ulonglong),('used',c.c_ulonglong)]
 class Util(c.Structure):_fields_=[('gpu',c.c_uint),('memory',c.c_uint)]
 try:
  library=c.CDLL('libnvidia-ml.so.1')
  signatures=[('nvmlInit_v2',[]),('nvmlShutdown',[]),('nvmlDeviceGetHandleByIndex_v2',[c.c_uint,c.POINTER(c.c_void_p)]),('nvmlDeviceGetUUID',[c.c_void_p,c.c_char_p,c.c_uint]),('nvmlDeviceGetUtilizationRates',[c.c_void_p,c.POINTER(Util)]),('nvmlDeviceGetMemoryInfo',[c.c_void_p,c.POINTER(Memory)]),('nvmlDeviceGetPowerUsage',[c.c_void_p,c.POINTER(c.c_uint)]),('nvmlDeviceGetTotalEnergyConsumption',[c.c_void_p,c.POINTER(c.c_ulonglong)])]
  for name,args in signatures:f=getattr(library,name);f.argtypes=args;f.restype=c.c_int
  need(library.nvmlInit_v2()==0,'NVML_INIT_FAILED')
  while True:
   command=connection.recv()
   if command is None:break
   need(command=='sample','NVML_PROTOCOL');rows=[];clock=boot()
   for physical in(0,4):
    handle=c.c_void_p();need(library.nvmlDeviceGetHandleByIndex_v2(physical,c.byref(handle))==0,'NVML_DEVICE');buffer=c.create_string_buffer(96);need(library.nvmlDeviceGetUUID(handle,buffer,96)==0,'NVML_UUID');start=time.monotonic();util=Util();memory=Memory();power=c.c_uint();energy=c.c_ulonglong();uc=library.nvmlDeviceGetUtilizationRates(handle,c.byref(util));mc=library.nvmlDeviceGetMemoryInfo(handle,c.byref(memory));pc=library.nvmlDeviceGetPowerUsage(handle,c.byref(power));ec=library.nvmlDeviceGetTotalEnergyConsumption(handle,c.byref(energy));end=time.monotonic()
    rows.append({'physical_device':physical,'uuid':buffer.value.decode('ascii'),'clock_id':clock,'read_started_monotonic':start,'monotonic':end,'gpu_utilization_percent':util.gpu if uc==0 else None,'memory_utilization_percent':util.memory if uc==0 else None,'utilization_code':uc,'memory_used_bytes':memory.used if mc==0 else None,'memory_total_bytes':memory.total if mc==0 else None,'memory_code':mc,'power_mw':power.value if pc==0 else None,'power_code':pc,'total_energy_mj':energy.value if ec==0 else None,'energy_code':ec})
   connection.send({'rows':rows})
 except BaseException as error:
  try:connection.send({'error':str(error)if isinstance(error,Refused)else'NVML_PROBE_FAILED'})
  except(OSError,BrokenPipeError):pass
 finally:
  if library is not None:
   try:library.nvmlShutdown()
   except Exception:pass
  connection.close()
def load_energy(root):
 path=root/'tools/performance_energy.py';raw=path.read_bytes();need(hashlib.sha256(raw).hexdigest()==ENERGY_SHA,'PINNED_ENERGY_HELPER_REQUIRED');s=importlib.util.spec_from_file_location('pinned_concurrency_energy',path);h=importlib.util.module_from_spec(s);s.loader.exec_module(h);need(path.read_bytes()==raw,'ENERGY_HELPER_CHANGED');return h
def probe_class(h):
 class Probe(h.BoundedNVMLProbe):
  # Retain the existing bounded helper's owned-process close/terminate/reap path.
  def __call__(self,timeout):
   if self.process is None:
    context=multiprocessing.get_context('spawn');parent,child=context.Pipe();self.connection=parent;self.process=context.Process(target=_native_worker,args=(child,),daemon=True,name='tulshe-concurrent-nvml');self.process.start();child.close()
   self.connection.send('sample');need(self.connection.poll(timeout),'NVML_PROBE_TIMEOUT');value=self.connection.recv();need(type(value)is dict and 'error'not in value,value.get('error','NVML_PROTOCOL')if type(value)is dict else'NVML_PROTOCOL');return value['rows']
 return Probe
def validate_rows(rows,cfg,before,after):
 need(type(rows)is list and len(rows)==2 and {r.get('physical_device')for r in rows if type(r)is dict}=={0,4},'EXACT_DEVICE_SET')
 keys={'physical_device','uuid','clock_id','read_started_monotonic','monotonic','gpu_utilization_percent','memory_utilization_percent','utilization_code','memory_used_bytes','memory_total_bytes','memory_code','power_mw','power_code','total_energy_mj','energy_code'}
 for row in rows:
  need(set(row)==keys and type(row['physical_device'])is int and row['uuid']==cfg['expected_devices'][str(row['physical_device'])]and row['clock_id']==cfg['clock_id'],'EXACT_DEVICE_IDENTITY')
  need(all(finite(row[k])and before<=row[k]<=after for k in('read_started_monotonic','monotonic'))and row['read_started_monotonic']<=row['monotonic'],'PROBE_CLOCK')
  for prefix,fields in [('utilization',('gpu_utilization_percent','memory_utilization_percent')),('memory',('memory_used_bytes','memory_total_bytes')),('power',('power_mw',)),('energy',('total_energy_mj',))]:
   rc=row[prefix+'_code'];need(type(rc)is int and 0<=rc<=999,'NVML_STATUS')
   for key in fields:need((type(row[key])is int and 0<=row[key]<=2**64-1)if rc==0 else row[key]is None,'NVML_VALUE')
  if row['utilization_code']==0:need(row['gpu_utilization_percent']<=100 and row['memory_utilization_percent']<=100,'UTILIZATION_RANGE')
  if row['memory_code']==0:need(row['memory_used_bytes']<=row['memory_total_bytes'],'MEMORY_RANGE')
 return rows
def main():
 os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,required=True);p.add_argument('--device-config',type=Path,required=True);p.add_argument('--device-config-sha256',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--seconds',type=float,default=1800);a=p.parse_args();need(os.getenv('TULSHE_CONCURRENT_NVML_SAMPLE')=='1','EXPLICIT_SAMPLER_OPT_IN');need(a.root.is_absolute()and a.root.resolve()==a.root,'EXPLICIT_PROJECT_ROOT');raw=owned(a.device_config);need(hashlib.sha256(raw).hexdigest()==a.device_config_sha256,'DEVICE_CONFIG_PIN');cfg=config(json.loads(raw));need(boot()==cfg['clock_id'],'HOST_BOOT_CHANGED');need(finite(a.seconds)and 1<=a.seconds<=1800,'SAMPLER_SECONDS_BOUND');out=a.output.absolute();parent=out.parent;need(parent.resolve()==parent and parent.is_dir()and parent.stat().st_uid==os.getuid()and parent.stat().st_mode&0o077==0 and not out.exists(),'FRESH_PRIVATE_OUTPUT');out.mkdir(mode=0o700);h=load_energy(a.root);probe=probe_class(h)();started=time.monotonic();deadline=started+a.seconds;stop=False;issues=[];rounds=0;bytes_count=0;last=None
 def signal_stop(_s,_f):
  nonlocal stop;stop=True
 previous={sig:signal.signal(sig,signal_stop)for sig in(signal.SIGINT,signal.SIGTERM)};write_new(out/'manifest-start.json',{'schema_version':'tulshe-concurrent-nvml-session-v1','owner':cfg['owner'],'clock_id':cfg['clock_id'],'started_monotonic':started,'deadline_monotonic':deadline,'interval_seconds':.25,'gate_ttl_seconds':2,'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'energy_helper_sha256':ENERGY_SHA,'device_config_sha256':a.device_config_sha256,'kernel_time_inferred':False,'exact_simultaneous_kernels_proven':False,'actual_cost':None});fd=os.open(out/'samples.ndjson',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 try:
  while not stop and time.monotonic()<deadline and rounds<7201:
   stop_path=out/'stop'
   if stop_path.exists():need(json.loads(owned(stop_path)).get('owner')==cfg['owner'],'OWNED_STOP_REQUIRED');break
   need(owned(a.device_config)==raw and boot()==cfg['clock_id'],'CONFIG_OR_BOOT_CHANGED');before=time.monotonic();rows=probe(timeout=min(1,deadline-before));after=time.monotonic();validate_rows(rows,cfg,before,after);rounds+=1
   for row in rows:
    data=packed({'round':rounds,**row});bytes_count+=len(data);need(bytes_count<=MAX_BYTES,'SAMPLE_BYTE_BOUND');offset=0
    while offset<len(data):offset+=os.write(fd,data[offset:])
   os.fsync(fd);last={'schema_version':'tulshe-concurrent-nvml-gate-v1','status':'observing','owner':cfg['owner'],'clock_id':cfg['clock_id'],'round':rounds,'observed_monotonic':after,'devices':rows,'kernel_time_inferred':False,'exact_simultaneous_kernels_proven':False};atomic(out/'gate.json',last);remaining=deadline-time.monotonic()
   if remaining>0:time.sleep(min(.25,remaining))
 except BaseException as error:issues.append(str(error)if isinstance(error,Refused)else type(error).__name__)
 finally:
  os.fsync(fd);os.close(fd)
  try:probe.close()
  except BaseException as error:issues.append(type(error).__name__)
  for sig,handler in previous.items():signal.signal(sig,handler)
  if last is not None:atomic(out/'gate.json',{**last,'status':'closed'})
  result={'schema_version':'tulshe-concurrent-nvml-session-v1','owner':cfg['owner'],'clock_id':cfg['clock_id'],'started_monotonic':started,'finished_monotonic':time.monotonic(),'rounds':rounds,'sample_bytes':bytes_count,'sample_sha256':hashlib.sha256((out/'samples.ndjson').read_bytes()).hexdigest(),'issues':issues,'session_closed':True,'kernel_time_inferred':False,'exact_simultaneous_kernels_proven':False,'per_request_energy_joules':None,'actual_cost':None};write_new(out/'manifest.json',result)
 print(json.dumps({'passed':not issues,'rounds':rounds,'session_closed':True,'issues':issues,'exact_simultaneous_kernels_proven':False}));return 0 if not issues else 1
if __name__=='__main__':raise SystemExit(main())
