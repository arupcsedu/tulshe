"""Retain bounded diagnostics from this invocation's isolated browser fixture."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

DIRECTORIES={
    'fixed_json':'fixed-json-browser','public_sglang':'public-sglang-browser',
    'execution_leases':'execution-leases-browser','outline_json':'outline-json-browser',
    'calculator_tools':'calculator-browser','mcp_sessions':'mcp-sessions-browser',
}
FILES=('report.json','checks.json','diagnostics.json','api.log','worker.log','web.log','browser.log')
MAX_FILE_BYTES=4*1024*1024


def capture(root,reports,receipt,*,script,name,stamp):
    raw=receipt.get('private_logs')
    if raw is None:return {'available':False,'reason':'fixture_did_not_report_logs','files':[]}
    if (script not in DIRECTORIES or not re.fullmatch('[a-z]+(?:-[a-z]+)*',name)
            or not re.fullmatch('[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6}',stamp)):
        raise ValueError('Unexpected browser diagnostic namespace')
    root=Path(root).resolve();folder=Path(raw)
    expected=root/'.data'/DIRECTORIES[script]/stamp
    reports=Path(reports).resolve()
    if (folder!=expected or folder.resolve()!=expected or not folder.is_dir()
            or not reports.is_relative_to(root/'.data')):
        raise ValueError('Browser diagnostics must belong to this exact isolated invocation')
    target=reports/(name+'-diagnostics')
    if target.is_symlink() or target.resolve()!=target:
        raise ValueError('Browser diagnostic output must be an owned directory')
    target.mkdir(parents=True,exist_ok=True)
    files=[]
    for filename in FILES:
        path=folder/filename
        if not path.exists() and not path.is_symlink():continue
        descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(descriptor,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):raise ValueError('Browser diagnostics require regular files')
            truncated=info.st_size>MAX_FILE_BYTES
            if truncated:
                marker=b'\n[... bounded diagnostic preview ...]\n'
                head=(MAX_FILE_BYTES-len(marker))//2;tail=MAX_FILE_BYTES-len(marker)-head
                content=stream.read(head);stream.seek(-tail,os.SEEK_END)
                content+=marker+stream.read(tail)
            else:content=stream.read(MAX_FILE_BYTES)
        copied=filename+'.preview.txt' if truncated else filename
        destination=target/copied
        with destination.open('xb') as output:output.write(content)
        files.append({'source_name':filename,'file':copied,'source_size_bytes':info.st_size,
            'captured_size_bytes':len(content),'truncated':truncated,
            'sha256':hashlib.sha256(content).hexdigest()})
    manifest={'available':bool(files),'scope':'Only this invocation\'s whitelisted fixture diagnostics; large files are marked bounded previews. Keys, profiles, control and runtime data are excluded.',
        'source_directory':str(expected.relative_to(root)),'directory':target.name,'files':files}
    with (target/'manifest.json').open('x') as output:output.write(json.dumps(manifest,indent=2)+'\n')
    return manifest
