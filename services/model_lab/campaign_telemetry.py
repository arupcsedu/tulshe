"""Host operation and controller-reservation wall clocks, never GPU busy time.

The reservation is measured only while this process owns the real controller
flock and unchanged selected-device admission marker. It includes CPU and idle
time. It does not establish NVIDIA hardware exclusive mode or kernel occupancy.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

SCHEMA = 'ltx-campaign-host-resource-telemetry-v1'
RESERVATION_SCOPE = 'controller_admission_reserved_device_seconds'
PIPELINE_SCOPE = 'host_entry_through_post_cleanup_before_telemetry_persistence'


def require(value, code):
    if not value: raise ValueError(code)


def _sha(raw): return hashlib.sha256(raw).hexdigest()


def _regular(path, *, nonempty=False):
    path=Path(path)
    require(path.is_absolute() and path.resolve()==path, 'TELEMETRY_LEASE_PATH')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        before=os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_uid==os.getuid()
            and before.st_mode&0o077==0 and before.st_nlink==1 and before.st_size<=4096
            and (not nonempty or before.st_size>0), 'TELEMETRY_LEASE_FILE')
        raw=os.read(fd,4097);after=os.fstat(fd)
        seal=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
        require(len(raw)==before.st_size and seal(before)==seal(after)==seal(path.lstat()), 'TELEMETRY_LEASE_CHANGED')
        return before,raw
    finally:os.close(fd)


def _own_controller_lock(path, info):
    """Prove this host PID owns the exact flock, rather than trusting a flag."""
    fd=os.open(path,os.O_RDWR|os.O_NOFOLLOW)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:pass
        else:
            fcntl.flock(fd,fcntl.LOCK_UN)
            raise ValueError('TELEMETRY_CONTROLLER_NOT_EXCLUSIVE')
    finally:os.close(fd)
    identity=f'{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}'
    try:rows=Path('/proc/locks').read_text().splitlines()
    except OSError:raise ValueError('TELEMETRY_CONTROLLER_OWNER_UNAVAILABLE')from None
    matching=[row.split() for row in rows if identity in row.split()]
    require(len(matching)==1 and matching[0][1:4]==['FLOCK','ADVISORY','WRITE']
        and matching[0][4]==str(os.getpid()) and matching[0][5]==identity,
        'TELEMETRY_CONTROLLER_OWNER_UNCONFIRMED')
    return {'device':info.st_dev,'inode':info.st_ino,'host_pid':os.getpid(),'ownership_check':'host_proc_locks_and_competing_flock'}


def capture_lease(state_root, device):
    require(type(device)is int and device in{0,4}, 'TELEMETRY_DEVICE')
    root=Path(state_root);lock=root/'controller.lock';marker=root/'maintenance'/(str(device)+'.json')
    lock_info,_=_regular(lock);ownership=_own_controller_lock(lock,lock_info)
    marker_info,raw=_regular(marker,nonempty=True)
    try:value=json.loads(raw)
    except (ValueError,UnicodeError):raise ValueError('TELEMETRY_ADMISSION_MARKER')from None
    require(type(value)is dict and set(value)=={'owner','device','profile'}
        and type(value['device'])is int and value['device']==device
        and type(value['owner'])is str and re.fullmatch('[0-9a-f]{32}',value['owner'])
        and type(value['profile'])is str and value['profile'], 'TELEMETRY_ADMISSION_MARKER')
    return {'physical_device':device,'controller_lock':ownership,
        'admission_marker':{'device':marker_info.st_dev,'inode':marker_info.st_ino,'sha256':_sha(raw),
            'owner_sha256':_sha(value['owner'].encode()),'profile':value['profile']}}


class Meter:
    def __init__(self, *, clock=None):
        self._clock=clock or time.monotonic_ns
        self.start=self._read();self.previous=self.start
        self.reservation_start=None;self.reservation_end=None;self.begin_lease=None;self.end_lease=None
        self.finished=False

    def _read(self):
        value=self._clock()
        require(type(value)is int and 0<value<2**63, 'TELEMETRY_MONOTONIC_CLOCK')
        return value

    def tick(self):
        value=self._read()
        require(value>=self.previous, 'TELEMETRY_MONOTONIC_CLOCK_REVERSED')
        self.previous=value
        return value

    def check_deadline(self, maximum_seconds):
        require(type(maximum_seconds)is int and maximum_seconds>0, 'TELEMETRY_PIPELINE_CAP')
        require(self.tick()-self.start<=maximum_seconds*10**9, 'CAMPAIGN_HOST_PIPELINE_TIMEOUT')

    def reserve(self, state_root, device):
        require(self.reservation_start is None and not self.finished, 'TELEMETRY_RESERVATION_REPLAY')
        self.begin_lease=capture_lease(state_root,device)
        self.reservation_start=self.tick()

    def release(self, state_root, device, *, drained, restored):
        require(self.reservation_start is not None and self.reservation_end is None
            and drained is True and restored is True, 'TELEMETRY_DRAIN_OR_RESTORE_UNCONFIRMED')
        self.end_lease=capture_lease(state_root,device)
        require(self.end_lease==self.begin_lease,'TELEMETRY_RESERVATION_OWNER_CHANGED')
        self.reservation_end=self.tick()
        require(self.reservation_end>self.reservation_start,'TELEMETRY_EMPTY_RESERVATION')

    def finish(self, *, intent_sha256, config_digest, profile_sha256, maximum_seconds):
        require(not self.finished and self.reservation_end is not None,'TELEMETRY_INCOMPLETE_OR_REPLAYED')
        self.check_deadline(maximum_seconds);end=self.previous
        require(end>=self.reservation_end>self.reservation_start>=self.start,'TELEMETRY_INTERVAL_ORDER')
        self.finished=True
        return {'schema_version':SCHEMA,'clock':'time.monotonic_ns',
            'intent_sha256':intent_sha256,'config_digest':config_digest,'profile_sha256':profile_sha256,
            'pipeline':{'scope':PIPELINE_SCOPE,'start_ns':self.start,'end_ns':end,'duration_ns':end-self.start,
                'maximum_seconds':maximum_seconds,'includes_base_and_input_preparation':True,
                'includes_controller_wait_custody_drain_restore_and_input_cleanup':True,
                'excludes_final_telemetry_signing_and_persistence':True},
            'reservation':{'scope':RESERVATION_SCOPE,'start_ns':self.reservation_start,
                'end_ns':self.reservation_end,'duration_ns':self.reservation_end-self.reservation_start,
                'lease_begin':self.begin_lease,'lease_end':self.end_lease,
                'includes_cpu_and_idle_time':True,'kernel_busy_time_measured':False,
                'hardware_exclusive_mode_claimed':False}}


def validate(value, *, intent_sha256, config_digest, profile_sha256, device, maximum_seconds):
    require(type(value)is dict and set(value)=={'schema_version','clock','intent_sha256','config_digest','profile_sha256','pipeline','reservation'}
        and value['schema_version']==SCHEMA and value['clock']=='time.monotonic_ns'
        and value['intent_sha256']==intent_sha256 and value['config_digest']==config_digest
        and value['profile_sha256']==profile_sha256, 'TELEMETRY_SIGNED_SCOPE')
    pipeline,reservation=value['pipeline'],value['reservation']
    require(type(pipeline)is dict and set(pipeline)=={'scope','start_ns','end_ns','duration_ns','maximum_seconds',
        'includes_base_and_input_preparation','includes_controller_wait_custody_drain_restore_and_input_cleanup',
        'excludes_final_telemetry_signing_and_persistence'}
        and type(reservation)is dict and set(reservation)=={'scope','start_ns','end_ns','duration_ns','lease_begin','lease_end',
        'includes_cpu_and_idle_time','kernel_busy_time_measured','hardware_exclusive_mode_claimed'}, 'TELEMETRY_INTERVAL_SCHEMA')
    for interval in [pipeline,reservation]:
        require(all(type(interval.get(key))is int and 0<interval[key]<2**63 for key in ['start_ns','end_ns','duration_ns'])
            and interval['end_ns']>interval['start_ns']
            and interval['end_ns']-interval['start_ns']==interval['duration_ns'], 'TELEMETRY_INTERVAL_ARITHMETIC')
    require(pipeline.get('scope')==PIPELINE_SCOPE and pipeline.get('maximum_seconds')==maximum_seconds
        and pipeline['start_ns']<=reservation['start_ns']<reservation['end_ns']<=pipeline['end_ns']
        and pipeline['duration_ns']<=maximum_seconds*10**9
        and pipeline.get('includes_base_and_input_preparation')is True
        and pipeline.get('includes_controller_wait_custody_drain_restore_and_input_cleanup')is True
        and pipeline.get('excludes_final_telemetry_signing_and_persistence')is True, 'TELEMETRY_PIPELINE_SCOPE')
    require(reservation.get('scope')==RESERVATION_SCOPE and reservation.get('includes_cpu_and_idle_time')is True
        and reservation.get('kernel_busy_time_measured')is False
        and reservation.get('hardware_exclusive_mode_claimed')is False
        and reservation.get('lease_begin')==reservation.get('lease_end'), 'TELEMETRY_RESERVATION_SCOPE')
    lease=reservation.get('lease_begin')
    require(type(lease)is dict and lease.get('physical_device')==device and type(lease.get('physical_device'))is int
        and set(lease)=={'physical_device','controller_lock','admission_marker'}, 'TELEMETRY_SIGNED_LEASE')
    lock,marker=lease['controller_lock'],lease['admission_marker']
    require(type(lock)is dict and set(lock)=={'device','inode','host_pid','ownership_check'}
        and all(type(lock[key])is int and lock[key]>0 for key in ['device','inode','host_pid'])
        and lock['ownership_check']=='host_proc_locks_and_competing_flock'
        and type(marker)is dict and set(marker)=={'device','inode','sha256','owner_sha256','profile'}
        and all(type(marker[key])is int and marker[key]>0 for key in ['device','inode'])
        and all(type(marker[key])is str and re.fullmatch('[0-9a-f]{64}',marker[key])for key in ['sha256','owner_sha256'])
        and type(marker['profile'])is str and marker['profile'], 'TELEMETRY_LEASE_IDENTITY')
    return {'pipeline_wall_seconds':pipeline['duration_ns']/10**9,
        'allocated_gpu_seconds':reservation['duration_ns']/10**9,
        'gpu_measurement_scope':RESERVATION_SCOPE,'kernel_busy_seconds':None}
