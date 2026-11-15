import json,os
from pathlib import Path
import pytest
from .crypto import EncryptionError,Keyring,create_keyring,encrypt_file,decrypt_file,plaintext_temp,seal_json,open_json

@pytest.fixture
def ring(tmp_path,monkeypatch):
    path=tmp_path/'keys.json';create_keyring(path);monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(path));monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR',str(tmp_path/'plain'))
    return Keyring(path)

@pytest.mark.parametrize('size',[0,1,65535,65536,65537,262151])
def test_chunked_roundtrip_never_leaves_plaintext_cache(tmp_path,ring,size):
    clear=tmp_path/'source';clear.write_bytes(os.urandom(size));sealed=tmp_path/'sealed'
    metadata=encrypt_file(clear,sealed,context='artifact:tenantA:asset1',keyring=ring)
    assert metadata['plaintext_size']==size and sealed.read_bytes()!=clear.read_bytes()
    assert sealed.stat().st_mode & 0o077==0
    with plaintext_temp(sealed,context='artifact:tenantA:asset1',keyring=ring) as restored:
        assert restored.read_bytes()==clear.read_bytes();temporary=restored
    assert not temporary.exists()

@pytest.mark.parametrize('mutation',['payload','truncate','append','header'])
def test_cipher_authentication_tenant_binding_and_failed_publication(tmp_path,ring,mutation):
    clear=tmp_path/'source';clear.write_bytes(b'private synthetic object'*5000);sealed=tmp_path/'sealed'
    encrypt_file(clear,sealed,context='artifact:tenantA:asset1',keyring=ring);raw=bytearray(sealed.read_bytes())
    if mutation=='payload':raw[-22]^=1
    elif mutation=='truncate':raw=raw[:-1]
    elif mutation=='append':raw+=b'X'
    else:raw[20]^=1
    sealed.write_bytes(raw);target=tmp_path/'published'
    with pytest.raises(EncryptionError):decrypt_file(sealed,target,context='artifact:tenantA:asset1',keyring=ring)
    assert not target.exists()
    with pytest.raises(EncryptionError):decrypt_file(sealed,target,context='artifact:tenantB:asset1',keyring=ring)

def test_rotation_retains_old_decryption_and_aad_binds_records(tmp_path,ring):
    clear=tmp_path/'source';clear.write_bytes(b'synthetic record');old=tmp_path/'old';new=tmp_path/'new'
    old_meta=encrypt_file(clear,old,context='artifact:A:1',keyring=ring);record=seal_json({'appeal':'synthetic'},context='safety-case:1',keyring=ring)
    rotation=ring.rotate();new_meta=encrypt_file(clear,new,context='artifact:A:1',keyring=ring)
    assert old_meta['key_id']!=new_meta['key_id']==rotation['active_key_id']
    for path in (old,new):
        with plaintext_temp(path,context='artifact:A:1',keyring=ring) as restored:assert restored.read_bytes()==clear.read_bytes()
    assert open_json(record,context='safety-case:1',keyring=ring)=={'appeal':'synthetic'}
    with pytest.raises(EncryptionError):open_json(record,context='safety-case:2',keyring=ring)
    with pytest.raises(EncryptionError):ring.retire(old_meta['key_id'])
    ring.retire(old_meta['key_id'],verified_no_references=True)
    with pytest.raises(EncryptionError):decrypt_file(old,tmp_path/'result',context='artifact:A:1',keyring=ring)

def test_key_permissions_and_bounded_decode(tmp_path,ring):
    clear=tmp_path/'source';clear.write_bytes(b'x'*200);sealed=tmp_path/'sealed';encrypt_file(clear,sealed,context='a',keyring=ring)
    with pytest.raises(EncryptionError):decrypt_file(sealed,tmp_path/'result',context='a',max_bytes=199,keyring=ring)
    ring.path.chmod(0o644)
    with pytest.raises(EncryptionError):ring.read()

def test_concurrent_rotations_never_drop_a_newly_active_key(ring):
    from concurrent.futures import ThreadPoolExecutor
    first=ring.status()['active_key_id']
    with ThreadPoolExecutor(max_workers=4) as pool:rotations=list(pool.map(lambda _:ring.rotate(),range(8)))
    names=ring.status()['retained_key_ids']
    assert len(names)==9 and first in names
    assert all(row['active_key_id'] in names for row in rotations)
