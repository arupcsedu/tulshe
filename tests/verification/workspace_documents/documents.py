"""Inspect exact owned downloaded bytes before plaintext fixture disposal."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import zipfile

from tests.verification.research_sections.documents import InertHTML
from .fixtures import assert_sources


def inspect_downloads(folder):
    folder = Path(folder)
    fixture = json.loads((folder / 'fixture.json').read_text())
    receipt = json.loads((folder / 'browser-receipt.json').read_text())
    downloads = Path(fixture['downloads'])
    originals = {row['id']: (Path(fixture['originals_folder']) / fixture['originals'][key]['filename']).read_bytes()
                 for key, row in receipt['uploads'].items()}
    report = receipt['reports']['brief']['result']['report']
    for value in receipt['reports'].values():
        assert_sources(value['result']['report'], originals)
    assert json.loads((downloads / 'report.json').read_text()) == report
    first_source = report['sources'][0]
    raw_original = (downloads / 'authorized-original.txt').read_bytes()
    assert raw_original == originals[first_source['asset_id']]
    result = {'original_source_download_sha256': hashlib.sha256(raw_original).hexdigest(),
              'report_json_exact': True, 'documents': {}}
    for fmt in ('md', 'html', 'pdf'):
        path = downloads / ('workspace.' + fmt)
        raw = path.read_bytes()
        expected = receipt['exports'][fmt]
        fingerprint = hashlib.sha256(raw).hexdigest()
        assert fingerprint == expected['sha256'] and len(raw) == expected['size_bytes']
        current = {'passed': True, 'size_bytes': len(raw), 'sha256': fingerprint}
        if fmt == 'md':
            text = raw.decode('utf-8')
            appendix = text.split('```json\n', 1)[1].rsplit('\n```', 1)[0]
            assert text.count('```') == 2 and json.loads(appendix) == report
            assert 'বাংলা' in text and '<script>globalThis' not in text
            current['exact_report_appendix_verified'] = True
        elif fmt == 'html':
            text = raw.decode('utf-8')
            parsed = InertHTML()
            parsed.feed(text)
            assert not parsed.active_tags and not parsed.external_references
            assert json.loads(parsed.pre[-1]) == report
            current.update(exact_report_appendix_verified=True, active_tags=0, external_references=0)
        else:
            reader = shutil.which('pdftotext')
            if not reader:
                raise RuntimeError('The reviewed local PDF reader is required')
            decoded = subprocess.run([reader, str(path), '-'], capture_output=True,
                                     text=True, timeout=15, check=True)
            text = decoded.stdout
            assert raw.startswith(b'%PDF-')
            assert not any(marker in raw for marker in (b'/JavaScript', b'/OpenAction', b'/Launch', b'/URI'))
            assert 'Complete report and provenance' in text and report['layout_version'] in text
            from tests.verification.unicode_pdf.inspect_pdf import inspect_pdf
            current.update(text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                unicode_component=inspect_pdf(path, supported_texts=[
                    'ক্ষুদ্র শিক্ষার্থীর কর্মে জ্ঞানের শক্তি;', 'Latinবাংলা2026;', 'ক্\u200dষ ক্\u200cষ।']),
                glyph_scope='Verified Bengali/Latin component rendering; emoji, other scripts and human linguistic quality remain outside this profile.')
        compact = text.replace('\n', '').replace('\r', '')
        for section in report['sections']:
            assert section['title'] in text
        for source in report['sources']:
            assert source['digest'] in compact
        result['documents'][fmt] = current
    archive = (downloads / 'account-after-revocation.zip').read_bytes()
    assert hashlib.sha256(archive).hexdigest() == receipt['account_archive']['sha256']
    assert len(archive) == receipt['account_archive']['size_bytes']
    forbidden = (b'ORIGINAL_PRIVATE_ALPHA', b'ORIGINAL_PRIVATE_EXPIRY')
    with zipfile.ZipFile(BytesIO(archive)) as zipped:
        infos = zipped.infolist()
        assert sum(info.file_size for info in infos) <= 64 * 1024 * 1024
        for info in infos:
            assert not info.filename.startswith('/') and '..' not in Path(info.filename).parts
            with zipped.open(info) as stream:
                body = stream.read(64 * 1024 * 1024 + 1)
            assert not any(marker in body for marker in forbidden)
    result['revoked_content_absent_from_actual_account_zip'] = True
    result['passed'] = True
    return result
