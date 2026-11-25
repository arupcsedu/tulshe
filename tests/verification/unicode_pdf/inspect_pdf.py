"""Independent bounded Poppler inspection; no renderer or application imports."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shutil
import subprocess


def _tool(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError('The existing local PDF inspection tool is required: ' + name)
    return str(Path(path).resolve())


def _private_use(char):
    value = ord(char)
    return (0xE000 <= value <= 0xF8FF or 0xF0000 <= value <= 0xFFFFD
            or 0x100000 <= value <= 0x10FFFD)


def _space(text):
    # Poppler adds layout line/page whitespace. Do not normalize Unicode,
    # combining characters, joiners, punctuation, digits or script order.
    return re.sub(r'\s+', ' ', text).strip()


def inspect_pdf(path, supported_texts=()):
    """Read an owned PDF; validate visible text independently of its appendix.

    Callers own explicit campaign release and custody. The complete JSON
    appendix intentionally uses ensure_ascii=True and is checked separately by
    existing document verification; those archival escapes are legitimate.
    """
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 16 * 1024 * 1024:
        raise AssertionError('A bounded regular PDF file is required')
    raw = path.read_bytes()
    assert raw.startswith(b'%PDF-')
    assert not any(value in raw for value in (b'/JavaScript', b'/OpenAction', b'/Launch', b'/URI'))
    text_tool, font_tool = _tool('pdftotext'), _tool('pdffonts')
    extracted = subprocess.run([text_tool, '-enc', 'UTF-8', '-raw', str(path), '-'],
        capture_output=True, text=True, check=True, timeout=15).stdout
    visible = extracted.split('Complete report and provenance', 1)[0]
    assert '\ufffd' not in visible and not any(_private_use(char) for char in visible)
    assert not re.search(r'\\u09[89a-f][0-9a-f]', visible, flags=re.IGNORECASE)
    for original in supported_texts:
        assert isinstance(original, str) and original
        assert _space(original) in _space(visible), 'Supported logical text differs from the original input'
    listing = subprocess.run([font_tool, str(path)], capture_output=True,
                             text=True, check=True, timeout=15).stdout
    fonts = []
    for line in listing.splitlines()[2:]:
        fields = line.split()
        if not fields:
            continue
        assert len(fields) >= 8
        embedded, subset, unicode_map = fields[-5:-2]
        fonts.append({'name': fields[0], 'embedded': embedded == 'yes',
                      'subset': subset == 'yes', 'unicode_map': unicode_map == 'yes'})
    assert fonts and all(row['embedded'] and row['unicode_map'] for row in fonts)
    names = [re.sub(r'[^a-z]', '', row['name'].lower()) for row in fonts]
    assert any('dejavusans' in name for name in names)
    if any('\u0980' <= char <= '\u09ff' for char in visible):
        assert any('lohitbengali' in name for name in names)
    return {'passed': True, 'sha256': hashlib.sha256(raw).hexdigest(),
            'size_bytes': len(raw), 'text_sha256': hashlib.sha256(extracted.encode()).hexdigest(),
            'visible_text_sha256': hashlib.sha256(visible.encode()).hexdigest(),
            'supported_texts_verified': len(supported_texts), 'fonts': fonts,
            'replacement_or_private_use_characters': 0,
            'supported_bengali_unicode_escape_replacements': 0,
            'appendix_ascii_json_escapes_allowed': True,
            'tools': {name: {'path': value,
                'sha256': hashlib.sha256(Path(value).read_bytes()).hexdigest()}
                for name, value in [('pdftotext', text_tool), ('pdffonts', font_tool)]},
            'scope': 'Bengali/Latin component extraction and embedded-font checks; no human or model qualification.'}
