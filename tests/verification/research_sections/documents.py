"""Read only the campaign's three exact downloaded documents; no HTTP or models."""
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from .fixtures import assert_layout


class InertHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pre = []
        self.current = None
        self.active_tags = []
        self.external_references = []

    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'iframe', 'img', 'object', 'embed', 'audio', 'video'}:
            self.active_tags.append(tag)
        for name, value in attrs:
            if name.startswith('on') or name in {'src', 'href'} and value and not value.startswith('#'):
                self.external_references.append((name, value))
        if tag == 'pre':
            self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == 'pre' and self.current is not None:
            self.pre.append(''.join(self.current))
            self.current = None


def inspect_downloads(folder):
    folder = Path(folder)
    receipt = json.loads((folder / 'browser-receipt.json').read_text())
    report = receipt['brief']['result']['report']
    assert_layout(report)
    result = {}
    for fmt in ('md', 'html', 'pdf'):
        path = folder / 'downloads' / ('sections.' + fmt)
        if path.is_symlink() or path.resolve().parent != (folder / 'downloads').resolve():
            raise AssertionError('A document escaped its owned download folder')
        raw = path.read_bytes()
        expected = receipt['exports'][fmt]
        fingerprint = hashlib.sha256(raw).hexdigest()
        assert fingerprint == expected['download_sha256'] and len(raw) == expected['download_bytes']
        current = {'passed': True, 'size_bytes': len(raw), 'sha256': fingerprint,
                   'complete_provenance_appendix_present': True}
        if fmt == 'md':
            text = raw.decode('utf-8')
            assert text.count('```') == 2
            appendix = text.split('```json\n', 1)[1].rsplit('\n```', 1)[0]
            assert json.loads(appendix) == report
            assert 'বাংলা' in text and '<script>globalThis' not in text
            current['exact_report_appendix_verified'] = True
        elif fmt == 'html':
            text = raw.decode('utf-8')
            parser = InertHTML()
            parser.feed(text)
            assert not parser.active_tags and not parser.external_references
            assert json.loads(parser.pre[-1]) == report
            assert 'বাংলা' in text
            current.update(exact_report_appendix_verified=True, active_tags=0, external_references=0)
        else:
            reader = shutil.which('pdftotext')
            if not reader:
                raise RuntimeError('The reviewed existing local pdftotext reader is required')
            decoded = subprocess.run([reader, str(path), '-'], capture_output=True,
                                     text=True, timeout=15, check=True)
            text = decoded.stdout
            assert raw.startswith(b'%PDF-')
            assert not any(action in raw for action in (b'/JavaScript', b'/OpenAction', b'/Launch', b'/URI'))
            assert 'Complete report and provenance' in text
            assert report['layout_version'] in text
            for source in report['sources']:
                assert source['id'] in text
            for claim in report['claims']:
                assert claim['id'] in text
            current.update(text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                ascii_headings_and_evidence_verified=True,
                unsupported_glyphs='Existing Vera-font policy retains unsupported glyphs as Unicode escape text; no Bengali/emoji shaping qualification.')
        for section in report['sections']:
            assert section['title'] in text
        compact = text.replace('\n', '').replace('\r', '')
        for source in report['sources']:
            assert source['digest'] in compact
        result[fmt] = current
    return {'passed': True, 'documents': result, 'no_inference_or_network': True}
