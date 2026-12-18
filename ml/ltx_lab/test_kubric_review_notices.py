import hashlib
import json
from pathlib import Path
import pytest

from . import kubric_review_packet as packet


def source_fixture(tmp_path):
    root = tmp_path / 'source'; root.mkdir()
    readme = '''# Kubric-5D
Published dataset CC BY 4.0.
```
@inproceedings{vanhoorick2026anyview,
  title={AnyView},
  author={Van Hoorick, Basile and Chen, Dian},
  year={2026}
}
```
```
@inproceedings{greff2022kubric,
  title={Kubric},
  author={Greff, Klaus and Others},
  year={2022}
}
```
'''.encode()
    license_text = b'Test fixture for the unchanged CC BY 4.0 legal text.\n'
    (root / 'README.md').write_bytes(readme)
    (root / 'CC-BY-4.0.txt').write_bytes(license_text)
    documents = {name: {'path': name, 'sha256': packet.file_sha(root / name),
        'url': 'https://example.invalid/' + name} for name in ('README.md', 'CC-BY-4.0.txt')}
    manifest = {'source': {'license': 'CC-BY-4.0', 'documents': documents,
        'repository_revision': 'a'*40, 'url': 'https://example.invalid/data.tar.gz', 'sha256': 'b'*64}}
    output = tmp_path / 'packet'; output.mkdir()
    return root, manifest, output, license_text


def test_required_license_attribution_and_change_notice_are_preserved(tmp_path):
    root, manifest, output, license_text = source_fixture(tmp_path)
    notices = packet._notices(root, manifest, output)
    assert (output / notices['license_path']).read_bytes() == license_text
    notice = (output / notices['attribution_path']).read_text()
    for phrase in ['https://github.com/TRI-ML/Kubric-5D', 'https://creativecommons.org/licenses/by/4.0/',
        'Van Hoorick, Basile and Chen, Dian', 'greff2022kubric', 'Changes made by Tulshe',
        'unchanged byte copies', '17/49-frame derivatives', 'lossy H264', '10fps']:
        assert phrase in notice
    provenance = json.loads((output / notices['provenance_path']).read_bytes())
    assert provenance['archive_sha256'] == manifest['source']['sha256']
    assert provenance['source_documents']['README.md']['sha256'] == manifest['source']['documents']['README.md']['sha256']
    assert notices['license_sha256'] == hashlib.sha256(license_text).hexdigest()


def test_changed_snapshot_cannot_be_packaged_as_verified_notice(tmp_path):
    root, manifest, output, _ = source_fixture(tmp_path)
    (root / 'CC-BY-4.0.txt').write_bytes(b'changed')
    with pytest.raises(ValueError, match='SOURCE_DOCUMENT_CHANGED'):
        packet._notices(root, manifest, output)
    assert not (output / 'NOTICE.md').exists()


def test_missing_publisher_citation_fails_closed(tmp_path):
    root, manifest, output, _ = source_fixture(tmp_path)
    (root / 'README.md').write_text('Unattributed data CC BY 4.0')
    manifest['source']['documents']['README.md']['sha256'] = packet.file_sha(root / 'README.md')
    with pytest.raises(ValueError, match='ATTRIBUTION_UNAVAILABLE'):
        packet._notices(root, manifest, output)
