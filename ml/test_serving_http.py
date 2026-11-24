"""Pure transport-policy/source-format tests; no model or serving process."""
from email.message import Message
import hashlib
from pathlib import Path
import threading
from unittest.mock import Mock

import pytest

from .pipeline import digest
from . import serving_http as http


@pytest.mark.parametrize('changes',[
    {'max_connections':0},{'max_connections':True},{'max_connections':129},
    {'max_header_bytes':0},{'max_header_bytes':65537},{'max_body_bytes':16385},
    {'header_timeout':0},{'header_idle_timeout':float('nan')},
    {'body_timeout':float('inf')},{'body_idle_timeout':-1},{'write_timeout':False},
])
def test_transport_policy_rejects_unbounded_or_ambiguous_values(changes):
    with pytest.raises(ValueError):http.HTTPPolicy(**changes)


class Clock:
    now=0.0
    def __call__(self):return self.now


class Connection:
    def __init__(self,clock,chunks,delay=0):
        self.clock,self.chunks,self.delay=clock,list(chunks),delay
        self.timeout=None
    def settimeout(self,value):self.timeout=value
    def recv(self,size):
        if self.delay>self.timeout:
            self.clock.now+=self.timeout
            raise TimeoutError()
        self.clock.now+=self.delay
        if not self.chunks:return b''
        value=self.chunks.pop(0)
        if len(value)>size:self.chunks.insert(0,value[size:])
        return value[:size]


class ReaderServer:
    def __init__(self,policy):self.policy=policy;self.timeouts=0;self.phase='headers'
    def accepted_at(self,connection):return 0
    def set_phase(self,connection,phase):self.phase=phase
    def read_timed_out(self):self.timeouts+=1


def reader(monkeypatch,chunks,*,delay=0,**policy):
    clock=Clock();monkeypatch.setattr(http.time,'monotonic',clock)
    connection=Connection(clock,chunks,delay)
    server=ReaderServer(http.HTTPPolicy(**policy))
    return http._Input(connection,server),server,clock


@pytest.mark.parametrize('phase',['headers','body'])
def test_absolute_input_deadline_expires_despite_continuing_trickle(monkeypatch,phase):
    stream,server,clock=reader(monkeypatch,[b'x']*20,delay=.04,
        header_timeout=.1,header_idle_timeout=.09,body_timeout=.1,body_idle_timeout=.09)
    if phase=='body':stream.begin_body()
    with pytest.raises(http.InputTimeout):
        stream.readline() if phase=='headers' else stream.read(20)
    assert .1<=clock.now<.2 and server.timeouts==1


@pytest.mark.parametrize('phase',['headers','body'])
def test_idle_input_deadline_does_not_wait_for_absolute_budget(monkeypatch,phase):
    stream,server,clock=reader(monkeypatch,[b'x'],delay=1,
        header_timeout=5,header_idle_timeout=.1,body_timeout=5,body_idle_timeout=.1)
    if phase=='body':stream.begin_body()
    with pytest.raises(http.InputTimeout):
        stream.readline() if phase=='headers' else stream.read(1)
    assert clock.now==.1 and server.timeouts==1


def test_header_and_body_can_share_a_recv_without_losing_whole_json(monkeypatch):
    stream,server,clock=reader(monkeypatch,[b'POST /generate HTTP/1.0\r\n\r\n{"ok":true}'])
    assert stream.readline()==b'POST /generate HTTP/1.0\r\n'
    assert stream.readline()==b'\r\n'
    stream.begin_body();assert stream.read(11)==b'{"ok":true}'
    stream.finish_input();assert stream.deadline is None and stream.connection.timeout is None
    assert server.phase=='ready' and server.timeouts==0


def test_total_headers_are_bounded_across_separate_lines(monkeypatch):
    stream,_,_=reader(monkeypatch,[b'GET / HTTP/1.0\r\nX: aaa\r\nY: bbb\r\n\r\n'],max_header_bytes=24)
    assert stream.readline()==b'GET / HTTP/1.0\r\n'
    assert stream.readline()==b'X: aaa\r\n'
    with pytest.raises(http.HeaderLimit):stream.readline()


@pytest.mark.parametrize('headers',[
    [],[('Content-Length','0')],[('Content-Length','16385')],
    [('Content-Length','+2')],[('Content-Length','-2')],[('Content-Length',' 2')],
    [('Content-Length','٢')],[('Content-Length','2'),('Content-Length','2')],
    [('Content-Length','2'),('Transfer-Encoding','chunked')],
])
def test_invalid_body_framing_never_starts_body_read(headers):
    handler=http.BoundedHandler.__new__(http.BoundedHandler)
    handler.headers=Message()
    for key,value in headers:handler.headers[key]=value
    handler.server=ReaderServer(http.HTTPPolicy());handler.rfile=Mock()
    with pytest.raises(ValueError):handler.read_body()
    handler.rfile.begin_body.assert_not_called();handler.rfile.read.assert_not_called()


def test_declared_body_must_be_complete_even_when_short_bytes_are_valid_json():
    handler=http.BoundedHandler.__new__(http.BoundedHandler)
    handler.headers=Message();handler.headers['Content-Length']='20'
    handler.server=ReaderServer(http.HTTPPolicy());handler.rfile=Mock();handler.rfile.read.return_value=b'{}'
    with pytest.raises(ValueError):handler.read_body()
    handler.rfile.finish_input.assert_not_called()


def test_operation_admission_has_no_lock_queue_or_early_release():
    server=http.BoundedHTTPServer.__new__(http.BoundedHTTPServer)
    server._state_lock=threading.Lock();server._operation=threading.Lock()
    server._active_operations=0;server._closing=False
    first,second=object(),object();server._connections={first:{'phase':'ready'},second:{'phase':'ready'}}
    with server.operation(first):
        assert server._active_operations==1
        with pytest.raises(http.CellBusy):
            with server.operation(second):pytest.fail('A busy operation must not be entered')
        assert server._active_operations==1 and server._connections[first]['phase']=='work'
    assert server._active_operations==0
    with server.operation(second):assert server._active_operations==1


@pytest.mark.parametrize('private',[False,True])
@pytest.mark.parametrize('current',[False,True])
def test_source_formats_are_fixed_legacy_or_helper_inclusive(tmp_path,private,current):
    names=(http.PRIVATE_SOURCES if current else http.LEGACY_PRIVATE_SOURCES) if private else (http.PUBLIC_SOURCES if current else http.LEGACY_PUBLIC_SOURCES)
    for name in names:(tmp_path/name).write_text('frozen '+name)
    if not private and not current:(tmp_path/'__init__.py').write_bytes(Path(__file__).with_name('__init__.py').read_bytes())
    expected={name:hashlib.sha256(('frozen '+name).encode()).hexdigest() for name in names}
    assert http.source_files(tmp_path,private=private)==names
    assert http.source_hashes(tmp_path,private=private)==expected
    signed=digest(expected)
    if current:
        (tmp_path/'serving_http.py').unlink()
    else:
        (tmp_path/'serving_http.py').write_text('unbound helper')
    try:actual=digest(http.source_hashes(tmp_path,private=private))
    except ValueError:return
    assert actual!=signed


@pytest.mark.parametrize('dangling',[False,True])
def test_linked_helper_cannot_downgrade_to_unsigned_legacy_format(tmp_path,dangling):
    for name in http.LEGACY_PUBLIC_SOURCES:(tmp_path/name).write_text(name)
    target=tmp_path/'helper-target'
    if not dangling:target.write_text('helper')
    (tmp_path/'serving_http.py').symlink_to(target)
    assert http.source_files(tmp_path)==http.PUBLIC_SOURCES
    with pytest.raises(ValueError):http.source_hashes(tmp_path)


@pytest.mark.parametrize('entry',['pipeline','pretrained.pyc','pipeline.extra.so','__pycache__'])
def test_closed_snapshot_rejects_extra_importable_entries_but_repository_hashing_is_explicitly_open(tmp_path,entry):
    for name in http.PUBLIC_SOURCES:(tmp_path/name).write_text('frozen '+name)
    expected=http.source_hashes(tmp_path,closed=True)
    extra=tmp_path/entry
    if '.' not in entry:extra.mkdir()
    else:extra.write_bytes(b'unbound import candidate')
    assert http.source_hashes(tmp_path)==expected
    with pytest.raises(ValueError):http.source_hashes(tmp_path,closed=True)
