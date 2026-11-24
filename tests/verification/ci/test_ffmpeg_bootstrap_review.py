"""Independent bounded dependency/cache checks; no real network or shared tools."""
from dataclasses import FrozenInstanceError
import hashlib
import io
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile

import pytest

from tools.ci import ffmpeg


EXPECTED_DIRECTORY='ffmpeg-7.0.2-amd64-static'
EXPECTED_URLS=(
    'https://github.com/publicala/ffmpeg-static/releases/download/v7.0.2/ffmpeg-7.0.2-amd64-static.tar.xz',
    'https://johnvansickle.com/ffmpeg/releases/ffmpeg-7.0.2-amd64-static.tar.xz',
)
EXPECTED_ARCHIVE='abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67'
EXPECTED_BINARIES={
    'ffmpeg':'e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99',
    'ffprobe':'4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d',
}
FIXTURE_BINARIES={'ffmpeg':b'explicit trusted fixture ffmpeg','ffprobe':b'explicit trusted fixture ffprobe'}


def digest(value):return hashlib.sha256(value).hexdigest()


def fixture_archive(tmp_path,extra=None):
    path=tmp_path/'fixture.tar.xz'
    with tarfile.open(path,'w:xz') as archive:
        for name,value in FIXTURE_BINARIES.items():
            member=tarfile.TarInfo(EXPECTED_DIRECTORY+'/'+name);member.mode=0o755;member.size=len(value)
            archive.addfile(member,io.BytesIO(value))
        if extra is not None:
            archive.addfile(extra,io.BytesIO(b'x') if extra.isfile() else None)
    return path,ffmpeg._Pins(digest(path.read_bytes()),*(digest(FIXTURE_BINARIES[n]) for n in ('ffmpeg','ffprobe')))


def filesystem_state(root):
    result={}
    for path in sorted(root.rglob('*')):
        value=path.lstat();entry=[stat.S_IFMT(value.st_mode),stat.S_IMODE(value.st_mode),value.st_ino]
        if path.is_symlink():entry.append(os.readlink(path))
        elif path.is_file():entry.append(digest(path.read_bytes()))
        result[str(path.relative_to(root))]=entry
    return result


def test_production_sources_and_all_three_pins_are_closed_literals():
    assert ffmpeg.DIRECTORY==EXPECTED_DIRECTORY and ffmpeg.URLS==EXPECTED_URLS
    assert ffmpeg.PINS.archive==EXPECTED_ARCHIVE
    assert {name:getattr(ffmpeg.PINS,name) for name in EXPECTED_BINARIES}==EXPECTED_BINARIES
    with pytest.raises(FrozenInstanceError):ffmpeg.PINS.archive='0'*64


def test_curl_ignores_user_config_and_bounds_https_redirects_retries_size_and_wallclock(monkeypatch,tmp_path):
    calls=[]
    def timeout(argv,**options):
        calls.append((argv,options));raise subprocess.TimeoutExpired(argv,options['timeout'])
    monkeypatch.setattr(ffmpeg.subprocess,'run',timeout)
    with pytest.raises(ffmpeg.FetchError):ffmpeg._download(EXPECTED_URLS[0],tmp_path/'archive')
    argv,options=calls[0]
    assert argv[:2]==['curl','--disable'] and len(calls)==1
    for key,value in {'--proto':'=https','--proto-redir':'=https','--max-redirs':'3',
        '--connect-timeout':'10','--max-time':'60','--retry':'1','--retry-max-time':'75',
        '--max-filesize':str(128*1024*1024)}.items():assert argv[argv.index(key)+1]==value
    assert options['check'] is True and 0<options['timeout']<=90


def test_checksum_mismatch_stops_before_unpack_and_cleans_private_temp(monkeypatch,tmp_path):
    calls=[]
    def fetch(url,path):calls.append(url);path.write_bytes(b'untrusted incomplete archive')
    def unpack(*args):pytest.fail('A mismatched archive reached extraction')
    monkeypatch.setattr(ffmpeg,'_download',fetch);monkeypatch.setattr(ffmpeg,'_unpack',unpack)
    tools=tmp_path/'tools'
    with pytest.raises(ffmpeg.AcquisitionError,match='checksum'):ffmpeg.ensure_ffmpeg(tools)
    assert calls==[EXPECTED_URLS[0]] and list(tools.iterdir())==[]


def test_only_fetch_failure_falls_back_and_good_cache_never_fetches_or_changes(tmp_path):
    archive,pins=fixture_archive(tmp_path);calls=[]
    def fetch(url,path):
        calls.append(url)
        if len(calls)==1:path.write_bytes(b'partial');raise ffmpeg.FetchError('fixture timeout')
        assert not path.exists(),'Partial first-source bytes survived fallback'
        path.write_bytes(archive.read_bytes())
    tools=tmp_path/'tools';target=ffmpeg._acquire(tools,pins,fetch)
    assert calls==list(EXPECTED_URLS)
    before=filesystem_state(tools)
    assert ffmpeg._acquire(tools,pins,lambda *args:pytest.fail('Valid cache fetched'))==target
    assert filesystem_state(tools)==before and {p.name for p in tools.iterdir()}=={EXPECTED_DIRECTORY}


@pytest.mark.parametrize('kind',['empty','partial','corrupt','nonexecutable','directory_link','binary_link','dangling_binary'])
def test_invalid_or_linked_cache_is_never_fetched_or_replaced(tmp_path,kind):
    tools=tmp_path/'tools';tools.mkdir();victim=tmp_path/'victim';victim.mkdir();target=tools/EXPECTED_DIRECTORY
    if kind=='directory_link':target.symlink_to(victim,target_is_directory=True)
    else:target.mkdir()
    if kind not in {'empty','directory_link'}:
        for name,value in FIXTURE_BINARIES.items():
            if kind=='partial' and name=='ffprobe':continue
            path=target/name;path.write_bytes(value if kind!='corrupt' else b'wrong');path.chmod(0o755)
        if kind=='nonexecutable':(target/'ffprobe').chmod(0o644)
        if kind in {'binary_link','dangling_binary'}:
            (target/'ffmpeg').unlink();destination=victim/'outside'
            if kind=='binary_link':destination.write_bytes(FIXTURE_BINARIES['ffmpeg']);destination.chmod(0o755)
            (target/'ffmpeg').symlink_to(destination)
    pins=ffmpeg._Pins('0'*64,*(digest(FIXTURE_BINARIES[n]) for n in ('ffmpeg','ffprobe')));before=filesystem_state(tmp_path);calls=[]
    with pytest.raises((ffmpeg.AcquisitionError,OSError)):
        ffmpeg._acquire(tools,pins,lambda *args:calls.append(args))
    assert calls==[] and filesystem_state(tmp_path)==before


def test_fifo_cache_is_rejected_without_blocking_a_verifier(tmp_path):
    binary=tmp_path/'ffmpeg';os.mkfifo(binary,0o755)
    code='''import sys
from pathlib import Path
from tools.ci import ffmpeg
try:ffmpeg._sha256(Path(sys.argv[1]),binary=True)
except ffmpeg.AcquisitionError:pass
else:raise AssertionError("FIFO accepted as a regular executable")
'''
    result=subprocess.run([sys.executable,'-c',code,str(binary)],capture_output=True,text=True,timeout=3)
    assert result.returncode==0,result.stderr


@pytest.mark.parametrize('kind',['absolute','parent','backslash','symlink','hardlink','duplicate','long_name'])
def test_unsafe_tar_members_never_escape_or_leave_a_partial_cache(tmp_path,kind):
    name={'absolute':'/outside','parent':EXPECTED_DIRECTORY+'/../outside','backslash':EXPECTED_DIRECTORY+'/bad\\outside',
        'duplicate':EXPECTED_DIRECTORY+'/ffmpeg','long_name':EXPECTED_DIRECTORY+'/'+'x'*513}.get(kind,EXPECTED_DIRECTORY+'/unsafe')
    member=tarfile.TarInfo(name);member.size=1;member.mode=0o755
    if kind in {'symlink','hardlink'}:
        member.type=tarfile.SYMTYPE if kind=='symlink' else tarfile.LNKTYPE;member.linkname='../outside';member.size=0
    archive,pins=fixture_archive(tmp_path,member);tools=tmp_path/'tools'
    with pytest.raises(ffmpeg.AcquisitionError):ffmpeg._acquire(tools,pins,lambda url,path:path.write_bytes(archive.read_bytes()))
    assert list(tools.iterdir())==[] and not (tmp_path/'outside').exists()


@pytest.mark.parametrize('kind',['empty_directory','symlink'])
def test_publish_never_replaces_a_cache_appearing_after_initial_check(tmp_path,kind):
    archive,pins=fixture_archive(tmp_path);tools=tmp_path/'tools';target=tools/EXPECTED_DIRECTORY;victim=tmp_path/'victim';victim.mkdir();observed={}
    def fetch(url,path):
        path.write_bytes(archive.read_bytes())
        if kind=='empty_directory':target.mkdir()
        else:target.symlink_to(victim,target_is_directory=True)
        observed['inode']=target.lstat().st_ino
    with pytest.raises(ffmpeg.AcquisitionError,match='not replaced'):ffmpeg._acquire(tools,pins,fetch)
    assert target.lstat().st_ino==observed['inode'] and list(victim.iterdir())==[]
    assert {p.name for p in tools.iterdir()}=={EXPECTED_DIRECTORY}
