"""Foreground CPU development bridge to the unchanged authenticated decoder.

Only this host process uses Docker. App containers receive a read-only Unix
socket directory and their own0600 bearer-token copy, never a Docker socket.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import stat
import sys


class Refused(RuntimeError): pass
def need(value,code):
    if not value:raise Refused(code)


def runtime(root,dev):
    from infra.sandbox.build import PINS
    value=json.loads(dev.private_read(root/'.data/decode-runtime.json'))
    sources=['services/asset_processing/worker.py','infra/sandbox/Dockerfile','infra/sandbox/fonts.conf']
    expected={'version':1,'policy':'decode-cell-v1','source_sha256':{name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in sources},
              'tool_sha256':PINS,'network':'none','gpu':False}
    need(set(value)==set(expected)|{'image_id'}and {k:v for k,v in value.items()if k!='image_id'}==expected,'PINNED_DECODER_CONFIGURATION_REQUIRED')
    image=value['image_id'];need(type(image)is str and image.startswith('sha256:')and len(image)==71
                                 and all(c in'0123456789abcdef'for c in image[7:]),'PINNED_DECODER_IMAGE_REQUIRED')
    metadata=json.loads(dev.run(['docker','image','inspect',image],env=dev.clean_env(),capture=True))[0]
    config=metadata.get('Config')or{};env=dict(v.split('=',1)for v in config.get('Env',[])if'='in v)
    need(metadata.get('Id')==image and config.get('User')=='65532:65532'and config.get('WorkingDir')=='/work'
         and config.get('Entrypoint')==['python','/opt/sandbox/worker.py']and not config.get('Volumes')
         and env.get('NVIDIA_VISIBLE_DEVICES')=='void'and env.get('CUDA_VISIBLE_DEVICES')=='','PINNED_CPU_DECODER_IMAGE_REQUIRED')
    return value


def build(root,dev):
    main=root/'.data/runtime-env.json'
    need(not main.exists()and not main.is_symlink(),'CONFIGURED_MAIN_CHECKOUT_REFUSED')
    destination=root/'.data/decode-runtime.json'
    if not destination.exists()and not destination.is_symlink():
        from tools.ci.ffmpeg import ensure_ffmpeg
        ensure_ffmpeg(root/'.tools')
        dev.run([root/'.venv/bin/python','-m','infra.sandbox.build'],env=dev.clean_env())
    return runtime(root,dev)


def custody(path,record,dev):
    need(record['schema']==dev.BROKER_SCHEMA,'NEW_BROKER_STACK_REQUIRED')
    spec=json.loads(dev.private_read(path/'compose.json'))
    secret=spec['services']['keys']['environment']['TULSHE_CPU_DECODE_TOKEN']
    need(dev.private_read(path/'decode-host.token')==(secret+'\n').encode(),'BROKER_TOKEN_CHANGED')
    folder=path/'decode-socket';info=folder.lstat()
    need(stat.S_ISDIR(info.st_mode)and info.st_uid==os.getuid()and stat.S_IMODE(info.st_mode)==0o711,'BROKER_SOCKET_DIRECTORY_CHANGED')
    seal=json.loads(dev.private_read(path/'decode-host-seal.json'))
    need(seal=={'device':info.st_dev,'inode':info.st_ino,'uid':info.st_uid,'mode':0o711,
                'token_sha256':hashlib.sha256((secret+'\n').encode()).hexdigest()},'BROKER_CUSTODY_SEAL_CHANGED')
    return folder,secret


def directory_fd(folder):
    fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    before=os.fstat(fd);actual=folder.lstat()
    if (before.st_dev,before.st_ino)!=(actual.st_dev,actual.st_ino):os.close(fd);raise Refused('BROKER_DIRECTORY_DETACHED')
    return fd


def directory_guard(folder,fd):
    actual=folder.lstat();opened=os.fstat(fd)
    need(stat.S_ISDIR(actual.st_mode)and actual.st_uid==os.getuid()and stat.S_IMODE(actual.st_mode)==0o711
         and(actual.st_dev,actual.st_ino)==(opened.st_dev,opened.st_ino),'BROKER_DIRECTORY_DETACHED')


def ready(root,path,record,dev):
    import httpx
    folder,secret=custody(path,record,dev);expected=runtime(root,dev)
    fd=directory_fd(folder)
    try:
        directory_guard(folder,fd)
        info=os.stat('broker.sock',dir_fd=fd,follow_symlinks=False)
        need(stat.S_ISSOCK(info.st_mode)and info.st_uid==os.getuid(),'OWNED_BROKER_SOCKET_REQUIRED')
        with httpx.Client(transport=httpx.HTTPTransport(uds=f'/proc/self/fd/{fd}/broker.sock'),base_url='http://decode.internal',
                          headers={'Authorization':'Bearer '+secret},timeout=10,trust_env=False)as client:
            response=client.get('/internal/readiness');response.raise_for_status();value=response.json()
        directory_guard(folder,fd)
        after=os.stat('broker.sock',dir_fd=fd,follow_symlinks=False)
        need((info.st_dev,info.st_ino)==(after.st_dev,after.st_ino)and value.get('ready')is True
             and value.get('image_id')==expected['image_id']and value.get('policy')=='decode-cell-v1','AUTHENTICATED_DECODER_READINESS_REQUIRED')
        custody(path,record,dev)
        return {'ready':True,'mode':'broker','image_id':expected['image_id'],'gpu':False}
    finally:os.close(fd)


def container_token(dev,root=Path('/data/dev-keys')):
    value=os.getenv('TULSHE_CPU_DECODE_TOKEN','')
    if not value:return
    need(len(value)==64 and all(c in'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-'for c in value),'BROKER_TOKEN_FORMAT')
    path=root/'decode-broker.token';raw=(value+'\n').encode()
    if path.exists()or path.is_symlink():need(dev.private_read(path)==raw,'EXISTING_APP_BROKER_TOKEN_CHANGED')
    else:dev.private_write(path,raw)


def serve(root,path,record,dev):
    folder,secret=custody(path,record,dev);runtime(root,dev)
    scratch=Path('/dev/shm')/('tulshe-cpu-decode-'+record['owner'])
    scratch.mkdir(mode=0o700,exist_ok=True);dev.directory(scratch)
    receive=Path('/dev/shm/tulshe-decode-broker');receive.mkdir(mode=0o700,exist_ok=True);dev.directory(receive)
    state=path/'decode-state';state.mkdir(mode=0o700,exist_ok=True);dev.directory(state)
    env={**dev.clean_env(),'TULSHE_PROFILE':'cpu-dev','TULSHE_DATA_ROOT':str(state),'TULSHE_DECODE_MODE':'host',
         'TULSHE_DECODE_RUNTIME_FILE':str(root/'.data/decode-runtime.json'),'TULSHE_DECODE_TMPDIR':str(scratch),
         'TULSHE_DECODE_BROKER_TOKEN_FILE':str(path/'decode-host.token')}
    os.environ.clear();os.environ.update(env)
    # The unchanged broker module may import config lazily; initialize it only
    # after excluding ambient application DSNs and secret selectors.
    from services.asset_processing import broker
    import uvicorn
    broker.secret()
    fd=directory_fd(folder);listener=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);owned=None;primary=False
    try:
        directory_guard(folder,fd)
        try:os.stat('broker.sock',dir_fd=fd,follow_symlinks=False)
        except FileNotFoundError:pass
        else:raise Refused('EXISTING_BROKER_SOCKET_REFUSED')
        listener.bind(f'/proc/self/fd/{fd}/broker.sock')
        os.chmod('broker.sock',0o666,dir_fd=fd,follow_symlinks=False)
        owned=os.stat('broker.sock',dir_fd=fd,follow_symlinks=False)
        directory_guard(folder,fd);custody(path,record,dev)
        config=uvicorn.Config(broker.app,access_log=False,log_level='warning',lifespan='on')
        uvicorn.Server(config).run(sockets=[listener])
    except BaseException:
        primary=True;raise
    finally:
        listener.close()
        try:
            if owned is not None:
                directory_guard(folder,fd)
                current=os.stat('broker.sock',dir_fd=fd,follow_symlinks=False)
                with broker.TASK_LOCK:drained=not broker.TASKS
                need(drained and stat.S_ISSOCK(current.st_mode)and current.st_uid==os.getuid()
                     and(current.st_dev,current.st_ino)==(owned.st_dev,owned.st_ino),'BROKER_CLEANUP_UNCONFIRMED_RETAIN_SOCKET')
                os.unlink('broker.sock',dir_fd=fd);os.fsync(fd)
        except BaseException:
            if not primary:raise
        finally:os.close(fd)
