"""Original temporary annotation JSON, no media/runtime/provider authority."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tools import ltx_grounded_scoring as cli
from ml.ltx_lab.test_grounded_scoring import packet


def test_bounded_cli_executes_real_method_on_original_json_and_refuses_overwrite(tmp_path):
    tmp_path.chmod(0o700); original=tmp_path/'synthetic-observation.json'; output=tmp_path/'result.json'
    raw=json.dumps(packet()).encode(); original.write_bytes(raw); original.chmod(0o600)
    command=[sys.executable,'-B','-m','tools.ltx_grounded_scoring','score','--input',str(original),
        '--expected-sha256',hashlib.sha256(raw).hexdigest(),'--output',str(output)]
    result=subprocess.run(command,capture_output=True,text=True,timeout=10,check=True)
    metadata=json.loads(result.stdout); actual=json.loads(output.read_bytes())
    assert metadata['output_sha256']==hashlib.sha256(output.read_bytes()).hexdigest()
    assert actual['endpoints']['prompt_adherence']['value']==1.
    assert actual['endpoints']['primary']['value'] is None
    assert actual['quality_qualified'] is False and output.stat().st_mode & 0o077==0
    assert subprocess.run(command,capture_output=True,timeout=10).returncode!=0


@pytest.mark.parametrize('damage',['public','symlink','hardlink','pin','duplicate_keys','nonfinite'])
def test_unreviewed_file_alias_or_ambiguous_json_is_rejected(tmp_path,damage):
    path=tmp_path/'original'; raw=b'{"synthetic":1}'
    if damage=='duplicate_keys':raw=b'{"synthetic":1,"synthetic":2}'
    if damage=='nonfinite':raw=b'{"synthetic":NaN}'
    path.write_bytes(raw);path.chmod(0o600);pin=hashlib.sha256(raw).hexdigest()
    if damage=='public':path.chmod(0o644)
    if damage=='symlink':
        link=tmp_path/'link';link.symlink_to(path);path=link
    if damage=='hardlink':os.link(path,tmp_path/'alias')
    if damage=='pin':pin='0'*64
    with pytest.raises((ValueError,OSError)):cli.read_original(path,pin)
