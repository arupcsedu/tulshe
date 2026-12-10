"""Read-only public source/template checks; no private resource access."""
import hashlib,json
from pathlib import Path
from tools import native_template as template,native_bootstrap as bootstrap
from infra.gpu import two_a100 as ctl,research64k as long

ROOT=Path(__file__).resolve().parents[1]

def test_published_v1_stays_byte_exact():
    raw=(ROOT/'infra/gpu/rebuild/native-template-v1.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==template.V1_SHA256
    assert set(json.loads(raw)['cells'])==ctl.REBUILD_V1_CELLS

def test_v2_is_deterministic_bound_to_current_source_and_only_expands_explicit_cell():
    value=template.derive();raw=(ROOT/'infra/gpu/rebuild/native-template-v2.json').read_bytes()
    assert template.packed(value)==raw
    assert set(value['cells'])==ctl.REBUILD_V2_CELLS
    bootstrap.validate(value,ctl);bootstrap.source_guard(value,ROOT)
    old=json.loads((ROOT/'infra/gpu/rebuild/native-template-v1.json').read_bytes())
    assert all(value['cells'][key]==body for key,body in old['cells'].items())
    assert {v['body']['Image']for v in value['cells'].values()}=={v['body']['Image']for v in old['cells'].values()}
    assert value['weights']==old['weights']and value['networks']==old['networks']

def test_new_v2_runtime_has_fresh_placeholders_and_no_authority_or_enabled_flag():
    value=template.derive();body=value['cells'][long.KEY]['body']
    assert body['Cmd']==long.COMMAND and body['Image']==long.IMAGE
    mounts={m['Target']:m for m in body['HostConfig']['Mounts']}
    assert mounts['/run/cell.token']['Source']=='${FILE:research64k_token}'
    assert mounts['/runtime']['Source']=='${DIR:research64k}'
    assert mounts['/models']['Source']=='${WEIGHT:weight06}'and mounts['/models']['ReadOnly']is True
    assert body['HostConfig']['DeviceRequests'][0]['DeviceIDs']==['0']
    cfg=value['files']['client_research64k']['content']
    assert cfg['enabled']is False and 'public_text_profile'not in cfg
    assert value['runtime_environment']['TULSHE_SGLANG_TEXT_64K_BF16_ENABLED']=='0'
