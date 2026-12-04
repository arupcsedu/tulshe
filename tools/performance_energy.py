#!/usr/bin/env python3
"""Opt-in NVML-only observations on expected physical GPUs0 and4.

No CUDA/model/SQL/container action. GPU electrical energy is not request energy,
node electricity, PUE or cost. Importing this module performs no hardware calls.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import signal
import stat
import time
import uuid

MAX_SECONDS=7200
MAX_ROUNDS=20000
MAX_BYTES=64*1024**2
OPT_IN='TULSHE_NATIVE_ENERGY_SAMPLE'

class SampleError(ValueError):pass

def need(value,code):
    if not value:raise SampleError(code)

def finite(value,low=0,high=1e18):
    return type(value)in{int,float}and math.isfinite(value)and low<=value<=high

def gpu_uuid(value):
    need(isinstance(value,str)and value.startswith('GPU-'),'EXPECTED_GPU_UUID')
    try:normalized='GPU-'+str(uuid.UUID(value[4:]))
    except ValueError:raise SampleError('EXPECTED_GPU_UUID')from None
    need(value==normalized,'EXPECTED_GPU_UUID');return value

def boot_id():
    value=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    need(str(uuid.UUID(value))==value,'HOST_BOOT_ID');return value

def sha(value):return hashlib.sha256(value).hexdigest()
def encoded(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n'
def write_new(path,value):
    data=encoded(value);fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,'wb',closefd=False)as stream:stream.write(data);stream.flush();os.fsync(fd)
    finally:os.close(fd)
    return sha(data)

def parameters(expected,seconds,interval,max_samples,max_gap):
    need(type(expected)is dict and set(expected)=={0,4},'ONLY_PHYSICAL_0_AND_4')
    need(len({gpu_uuid(v)for v in expected.values()})==2,'DISTINCT_EXPECTED_UUIDS')
    need(finite(seconds,1,MAX_SECONDS)and finite(interval,.1,10)and finite(max_gap,interval,30),'SAMPLING_BOUNDS')
    rounds=math.ceil(seconds/interval)+1
    need(type(max_samples)is int and 2<=max_samples<=MAX_ROUNDS and rounds<=MAX_ROUNDS,'SAMPLE_BOUND')

def _native_worker(connection):
    # NVML is loaded only in this owned, bounded, CPU-only observation process.
    import ctypes as c
    library=None
    try:
        library=c.CDLL('libnvidia-ml.so.1')
        for name,args in [('nvmlInit_v2',[]),('nvmlShutdown',[]),
          ('nvmlDeviceGetHandleByIndex_v2',[c.c_uint,c.POINTER(c.c_void_p)]),
          ('nvmlDeviceGetUUID',[c.c_void_p,c.c_char_p,c.c_uint]),
          ('nvmlDeviceGetPowerUsage',[c.c_void_p,c.POINTER(c.c_uint)]),
          ('nvmlDeviceGetTotalEnergyConsumption',[c.c_void_p,c.POINTER(c.c_ulonglong)])]:
            function=getattr(library,name);function.argtypes=args;function.restype=c.c_int
        need(library.nvmlInit_v2()==0,'NVML_INIT_FAILED')
        while True:
            command=connection.recv()
            if command is None:break
            need(command=='sample','NVML_PROBE_PROTOCOL')
            clock=boot_id();rows=[]
            for physical in(0,4):
                handle=c.c_void_p();need(library.nvmlDeviceGetHandleByIndex_v2(physical,c.byref(handle))==0,'NVML_DEVICE_UNAVAILABLE')
                buffer=c.create_string_buffer(96);need(library.nvmlDeviceGetUUID(handle,buffer,96)==0,'NVML_UUID_UNAVAILABLE')
                identity=buffer.value.decode('ascii');start=time.monotonic()
                energy=c.c_ulonglong();power=c.c_uint()
                ec=library.nvmlDeviceGetTotalEnergyConsumption(handle,c.byref(energy))
                pc=library.nvmlDeviceGetPowerUsage(handle,c.byref(power));end=time.monotonic()
                rows.append({'physical_device':physical,'uuid':identity,'clock_id':clock,'monotonic':end,
                    'read_started_monotonic':start,'read_finished_monotonic':end,'wall_time':time.time(),
                    'total_energy_mj':energy.value if ec==0 else None,'energy_code':ec,
                    'power_mw':power.value if pc==0 else None,'power_code':pc})
            connection.send({'rows':rows})
    except BaseException as error:
        try:connection.send({'error':str(error)if isinstance(error,SampleError)else'NVML_PROBE_FAILED'})
        except(OSError,BrokenPipeError):pass
    finally:
        if library is not None:
            try:library.nvmlShutdown()
            except Exception:pass
        connection.close()

class BoundedNVMLProbe:
    """One private NVML observer; no unbounded native call in the sampler parent."""
    def __init__(self):self.process=None;self.connection=None
    def __call__(self,timeout):
        if self.process is None:
            context=multiprocessing.get_context('spawn');parent,child=context.Pipe()
            self.process=context.Process(target=_native_worker,args=(child,),daemon=True,name='tulshe-nvml-observer')
            self.connection=parent;self.process.start();child.close()
        self.connection.send('sample')
        need(self.connection.poll(timeout),'NVML_PROBE_TIMEOUT')
        value=self.connection.recv()
        need(type(value)is dict and 'error'not in value,value.get('error','NVML_PROBE_PROTOCOL')if type(value)is dict else'NVML_PROBE_PROTOCOL')
        return value['rows']
    def close(self):
        if self.process is None:return
        try:
            if self.process.is_alive():self.connection.send(None)
        except(OSError,BrokenPipeError):pass
        self.process.join(timeout=.5)
        if self.process.is_alive():self.process.terminate();self.process.join(timeout=.5)
        if self.process.is_alive():self.process.kill();self.process.join(timeout=.5)
        self.connection.close();need(not self.process.is_alive(),'OWN_OBSERVER_CLEANUP_FAILED')

def run_session(output,expected,*,enabled=False,seconds=1800,interval=.5,max_samples=MAX_ROUNDS,max_gap=2,
                probe=None,clock=time.monotonic,wall=time.time,boot=boot_id,sleep=time.sleep,stopped=lambda:False):
    need(enabled is True,'EXPLICIT_ENERGY_OPT_IN_REQUIRED')
    parameters(expected,seconds,interval,max_samples,max_gap)
    output=Path(output).absolute();parent=output.parent
    need(parent.resolve()==parent and parent.is_dir()and parent.stat().st_uid==os.getuid()and not parent.stat().st_mode&0o077,'PRIVATE_PARENT_REQUIRED')
    need(not output.exists()and not output.is_symlink(),'NEW_PRIVATE_OUTPUT_REQUIRED')
    output.mkdir(mode=0o700)
    own_probe=probe is None;probe=BoundedNVMLProbe()if own_probe else probe
    started=clock();wall_start=wall();initial_boot=boot();deadline=started+seconds
    initial={'schema_version':'1.0.0','status':'RUNNING','clock_id':initial_boot,'expected_devices':expected,
      'started_monotonic':started,'started_wall_time':wall_start,'anchor_after_monotonic':clock(),
      'limits':{'seconds':seconds,'interval_seconds':interval,'max_samples_per_device':max_samples,'max_gap_seconds':max_gap}}
    write_new(output/'manifest.json',initial)
    path=output/'samples.ndjson';fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    rows={0:[],4:[]};issues=Counter();rounds=0;total_bytes=0;stop_reason='duration';fatal=False
    sample_hash=hashlib.sha256()
    try:
        while rounds<max_samples:
            if stopped():stop_reason='operator';break
            stop_file=output/'stop'
            if stop_file.exists()or stop_file.is_symlink():
                st=stop_file.lstat();need(stat.S_ISREG(st.st_mode)and st.st_nlink==1 and st.st_uid==os.getuid()and not st.st_mode&0o077,'INVALID_STOP_FILE')
                stop_reason='operator';break
            before=clock()
            if before>=deadline:break
            need(boot()==initial_boot,'HOST_BOOT_CHANGED')
            try:reading=probe(timeout=min(5,deadline-before))
            except Exception as error:
                label=str(error)if isinstance(error,SampleError)else'PROBE_UNAVAILABLE'
                issues[label]+=1;stop_reason='probe_error';fatal=True;break
            after=clock();need(finite(after)and before<=after,'HOST_MONOTONIC_REGRESSION')
            need(boot()==initial_boot,'HOST_BOOT_CHANGED')
            need(type(reading)is list and len(reading)==2 and {r.get('physical_device')for r in reading if type(r)is dict}=={0,4},'PROBE_DEVICE_SET')
            rounds+=1
            for value in sorted(reading,key=lambda r:r['physical_device']):
                physical=value['physical_device'];row=dict(value)
                need(set(row)=={'physical_device','uuid','clock_id','monotonic','read_started_monotonic','read_finished_monotonic','wall_time','total_energy_mj','energy_code','power_mw','power_code'},'PROBE_FIELDS')
                need(row['clock_id']==initial_boot and finite(row['wall_time'])and
                    all(finite(row[k])and before<=row[k]<=after for k in('monotonic','read_started_monotonic','read_finished_monotonic'))and
                    row['read_started_monotonic']<=row['read_finished_monotonic']==row['monotonic'],'PROBE_CLOCK_BINDING')
                need(all(type(row[k])is int and 0<=row[k]<=999 for k in('energy_code','power_code')),'NVML_STATUS')
                row['identity_status']='verified'if row['uuid']==expected[physical]else'device_identity_changed'
                if row['identity_status']!='verified':issues['DEVICE_IDENTITY_CHANGED']+=1;fatal=True;stop_reason='identity_changed'
                for prefix,key in [('energy','total_energy_mj'),('power','power_mw')]:
                    rc=row[prefix+'_code'];value=row[key]
                    need((type(value)is int and 0<=value<=2**64-1)if rc==0 else value is None,'NVML_VALUE')
                    row[prefix+'_status']='ok'if rc==0 else'unsupported'if rc==3 else'error'
                    if rc:issues[prefix.upper()+'_'+row[prefix+'_status'].upper()]+=1
                if rows[physical]:
                    previous=rows[physical][-1];gap=row['monotonic']-previous['monotonic']
                    need(gap>0,'SAMPLE_MONOTONIC_REGRESSION');row['gap_seconds']=gap
                    if gap>max_gap:issues['SAMPLE_GAP']+=1
                    if previous['total_energy_mj']is not None and row['total_energy_mj']is not None and row['total_energy_mj']<previous['total_energy_mj']:
                        issues['ENERGY_COUNTER_RESET']+=1;row['energy_status']='reset'
                else:row['gap_seconds']=None
                rows[physical].append(row)
                data=encoded(row);total_bytes+=len(data);need(total_bytes<=MAX_BYTES,'SAMPLE_FILE_BOUND')
                offset=0
                while offset<len(data):offset+=os.write(fd,data[offset:])
                sample_hash.update(data)
            os.fsync(fd)
            if fatal:break
            remaining=deadline-clock()
            if remaining<=0:break
            sleep(min(interval,remaining))
        if rounds>=max_samples and clock()<deadline:stop_reason='sample_limit';issues['SAMPLE_LIMIT_BEFORE_DURATION']+=1
    except Exception as error:
        issues[str(error)if isinstance(error,SampleError)else'SAMPLER_FAILED']+=1;stop_reason='sampler_error';fatal=True
    finally:
        os.fsync(fd);os.close(fd)
        if own_probe:
            try:probe.close()
            except Exception:issues['OWN_OBSERVER_CLEANUP_FAILED']+=1;fatal=True
    ended=clock();wall_end=wall();end_boot=boot();same_boot=end_boot==initial_boot
    if not same_boot:issues['HOST_BOOT_CHANGED']+=1;fatal=True
    devices=[]
    for physical in(0,4):
        values=rows[physical];gaps=[r['gap_seconds']for r in values if r['gap_seconds']is not None]
        identity_ok=all(r['identity_status']=='verified'for r in values)and same_boot
        cadence_ok=not gaps or max(gaps)<=max_gap
        energy_ok=len(values)>=2 and identity_ok and cadence_ok and all(r['energy_status']=='ok'for r in values)
        power_ok=len(values)>=2 and identity_ok and cadence_ok and all(r['power_status']=='ok'for r in values)
        if len(values)<2:issues['INSUFFICIENT_'+str(physical)]+=1
        counter_j=(values[-1]['total_energy_mj']-values[0]['total_energy_mj'])/1000 if energy_ok else None
        sampled_j=sum((a['power_mw']+b['power_mw'])/2000*(b['monotonic']-a['monotonic'])for a,b in zip(values,values[1:]))if power_ok else None
        devices.append({'physical_device':physical,'sample_count':len(values),'max_gap_seconds':max(gaps,default=None),
          'identity_verified':identity_ok,'cadence_verified':cadence_ok,'energy_status_counts':dict(Counter(r['energy_status']for r in values)),
          'power_status_counts':dict(Counter(r['power_status']for r in values)),
          'counter_start_monotonic':values[0]['monotonic']if values else None,'counter_end_monotonic':values[-1]['monotonic']if values else None,
          'validated_counter_energy_joules':counter_j,'validated_counter_energy_kwh':counter_j/3600000 if counter_j is not None else None,
          'sampled_power_trapezoid_joules':sampled_j,'peak_power_watts':max((r['power_mw']/1000 for r in values if r['power_status']=='ok'),default=None),
          'counter_scope':'First-to-last successful observations with checked same boot/device and observed nondecrease; no claim that every unobserved hardware reset can be excluded.',
          'power_scope':'Trapezoids only between retained sample timestamps; no extrapolation to session anchors.'})
    wall_drift=(wall_end-wall_start)-(ended-started)
    result={**initial,'status':'FAIL'if fatal else'PARTIAL'if issues else'PASS','stop_reason':stop_reason,
      'finished_monotonic':ended,'finished_wall_time':wall_end,'finished_clock_id':end_boot,'same_boot':same_boot,
      'elapsed_seconds':ended-started,'planned_duration_complete':ended>=deadline,'wall_monotonic_drift_seconds':wall_drift,
      'wall_clock_consistent':abs(wall_drift)<=1,'sample_rounds':rounds,'issues':dict(issues),'devices':devices,
      'samples_file':{'filename':'samples.ndjson','bytes':total_bytes,'sha256':sample_hash.hexdigest()},
      'sampler_source_sha256':sha(Path(__file__).read_bytes()),'session_closed':True,
      'scope':{'electrical_boundary':'GPU only','window':'Whole sampled observation, including idle or other work.',
       'per_request_energy_joules':None,'node_energy_joules':None,'pue':None,'actual_cost':None,
       'kernel_time_inferred':False,'economic_qualified':False,'production_qualified':False}}
    temp=output/'manifest-final.private';write_new(temp,result);os.replace(temp,output/'manifest.json')
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--gpu0-uuid',required=True);parser.add_argument('--gpu4-uuid',required=True)
    parser.add_argument('--seconds',type=float,default=1800);parser.add_argument('--interval',type=float,default=.5)
    parser.add_argument('--max-samples',type=int,default=MAX_ROUNDS);parser.add_argument('--max-gap-seconds',type=float,default=2)
    args=parser.parse_args();need(os.getenv(OPT_IN)=='1','EXPLICIT_ENERGY_OPT_IN_REQUIRED')
    stopped=False
    def stop(_signum,_frame):
        nonlocal stopped;stopped=True
    previous={sig:signal.signal(sig,stop)for sig in(signal.SIGINT,signal.SIGTERM)}
    try:result=run_session(args.output,{0:args.gpu0_uuid,4:args.gpu4_uuid},enabled=True,seconds=args.seconds,interval=args.interval,
        max_samples=args.max_samples,max_gap=args.max_gap_seconds,stopped=lambda:stopped)
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)
    print(json.dumps({'status':result['status'],'sample_rounds':result['sample_rounds'],'stop_reason':result['stop_reason'],
      'samples_sha256':result['samples_file']['sha256'],'manifest_sha256':sha((args.output/'manifest.json').read_bytes()),
      'session_closed':result['session_closed'],'economic_qualified':False},sort_keys=True))
    return 0 if result['status']=='PASS'else 1

if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as error:
        print(json.dumps({'status':'FAIL','error_code':str(error)if isinstance(error,SampleError)else type(error).__name__,'economic_qualified':False},sort_keys=True));raise SystemExit(2)
