"""Actual pinned offline cells and authenticated Unix broker, no host fallback."""
import hashlib,json,os,secrets,shutil,struct,subprocess,sys,time,wave,zlib
from pathlib import Path
from uuid import uuid4
import httpx
import pytest
from services.asset_processing import client


@pytest.fixture
def decoder(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_PROFILE','cpu-dev');monkeypatch.setenv('TULSHE_DECODE_MODE','host')
    scratch=Path('/dev/shm')/('qa-independent-decode-'+uuid4().hex);scratch.mkdir(mode=0o700)
    monkeypatch.setenv('TULSHE_DECODE_TMPDIR',str(scratch))
    sample=tmp_path/'original.wav'
    with wave.open(str(sample),'wb') as stream:stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000);stream.writeframes(b'\x00\x10'*8000)
    try:yield sample,scratch,client.configuration()
    finally:shutil.rmtree(scratch,ignore_errors=True)


def reservation(path,mime='audio/wav'):
    return {'mime_type':mime,'size_bytes':path.stat().st_size,'checksum':hashlib.sha256(path.read_bytes()).hexdigest()}


def test_real_kernel_boundary_hides_credentials_gpu_network_and_writable_host(decoder,monkeypatch):
    sample,scratch,pin=decoder;monkeypatch.setenv('AWS_SECRET_ACCESS_KEY','independent-secret-never-forward')
    result=client._execute({'action':'isolation-test'},{},test_policy=True,timeout=5)
    assert result['uid']!=0 and result['network_connected'] is result['gpu_visible'] is False
    assert result['root_read_only'] is result['input_read_only'] is result['no_new_privileges'] is True
    assert result['seccomp']==2 and result['cgroups']['pids']==64
    assert result['cgroups']['cpu_quota']==result['cgroups']['cpu_period'] and result['work_inode_limit']==128
    assert 'noexec' in result['work_mount'] and 'AWS_SECRET_ACCESS_KEY' not in result['environment_keys']
    assert result['_sandbox']['image_id']==pin['image_id'] and list(scratch.iterdir())==[]
    full=client.validate_content(reservation(sample),sample)
    assert full['full_decode'] is True and full['_sandbox']['network']=='none'


def test_wrong_mime_checksum_and_png_bomb_are_rejected_then_valid_work_recovers(decoder,tmp_path):
    sample,scratch,_=decoder
    for row in [reservation(sample,'audio/mpeg'),{**reservation(sample),'checksum':'0'*64}]:
        with pytest.raises(client.SandboxError):client.validate_content(row,sample)
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    bomb=tmp_path/'bomb.png';bomb.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',65535,65535,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0'))+chunk(b'IEND',b''))
    with pytest.raises(client.SandboxError):client.validate_content(reservation(bomb,'image/png'),bomb)
    assert client.probe(sample)['full_decode'] is True and list(scratch.iterdir())==[]


def test_cancelled_actual_cell_is_removed_with_its_quarantine_and_followup_recovers(decoder,monkeypatch):
    sample,scratch,_=decoder;names=[];original=subprocess.Popen
    def observe(command,*args,**kwargs):
        if isinstance(command,list) and command[:2]==['docker','run'] and '--name' in command:names.append(command[command.index('--name')+1])
        return original(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'Popen',observe);started=time.monotonic()
    with pytest.raises(InterruptedError):client._execute({'action':'resource-test','kind':'sleep'},{},test_policy=True,timeout=8,cancelled=lambda:time.monotonic()-started>.5)
    assert names and time.monotonic()-started<5 and list(scratch.iterdir())==[]
    for name in names:assert subprocess.run(['docker','inspect',name],capture_output=True).returncode!=0
    assert client.probe(sample)['full_decode'] is True


def test_missing_changed_pin_and_nondev_host_mode_fail_closed_before_any_host_codec(decoder,tmp_path,monkeypatch):
    sample,_,pin=decoder;bad={**pin,'source_sha256':{**pin['source_sha256'],'services/asset_processing/worker.py':'0'*64}}
    path=tmp_path/'changed-pin.json';path.write_text(json.dumps(bad));monkeypatch.setenv('TULSHE_DECODE_RUNTIME_FILE',str(path))
    assert client.readiness()['ready'] is False
    with pytest.raises(client.SandboxUnavailable):client.probe(sample)
    monkeypatch.setenv('TULSHE_PROFILE','staging')
    with pytest.raises(client.SandboxUnavailable) as rejected:client.probe(sample)
    assert rejected.value.code=='sandbox_mode_required'


@pytest.fixture
def broker(decoder,tmp_path,monkeypatch):
    sample,_,_=decoder;socket=tmp_path/'broker.sock';token=tmp_path/'broker.token';token.write_text(secrets.token_hex(32));token.chmod(0o600)
    environment={**os.environ,'TULSHE_DECODE_BROKER_TOKEN_FILE':str(token)}
    process=subprocess.Popen([sys.executable,'-m','services.asset_processing.broker','--socket',str(socket)],env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+5
        while not socket.exists():
            assert process.poll() is None and time.monotonic()<deadline,'Independent private broker did not start'
            time.sleep(.02)
        monkeypatch.setenv('TULSHE_DECODE_MODE','broker');monkeypatch.setenv('TULSHE_DECODE_BROKER_SOCKET',str(socket));monkeypatch.setenv('TULSHE_DECODE_BROKER_TOKEN_FILE',str(token))
        yield sample,socket,token
    finally:process.terminate();process.wait(timeout=5)


def test_real_authenticated_broker_probes_without_exposing_host_paths_and_rejects_raw_methods(broker):
    sample,socket,token=broker
    with httpx.Client(transport=httpx.HTTPTransport(uds=str(socket)),base_url='http://decode.internal',trust_env=False) as http:
        assert http.get('/internal/readiness').status_code==401
        headers={'Authorization':'Bearer '+token.read_text()};assert http.get('/internal/readiness',headers=headers).status_code==200
        for operation in [{'action':'ffmpeg','arguments':['-i','/etc/passwd']},{'action':'probe','input':'/etc/passwd','options':{}},{'action':'resource-test','kind':'memory'}]:
            raw=b'abc';value={'version':1,'task_id':secrets.token_hex(16),'operation':operation,'files':[{'name':'f0','size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}],'timeout':5,'max_output_bytes':1024}
            response=http.post('/v1/process',headers=headers,content=json.dumps(value).encode()+b'\n'+raw)
            assert response.status_code==422 and response.json()=={'error':'decode_rejected'}
    result=client.probe(sample);assert result['full_decode'] is True and 'filename' not in result['format'] and 'tags' not in result['format']
