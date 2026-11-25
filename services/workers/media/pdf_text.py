"""Bounded Bengali and Latin PDF text with shaping and logical-text spans.

Font coverage is deliberately narrower than a font's complete cmap. Other
scripts retain visible Unicode escapes; this is no RTL or CJK renderer profile.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import hashlib
from importlib import resources
import json
import math
from pathlib import Path
import re
import unicodedata

from reportlab.platypus import Flowable

PROFILE = 'bengali-latin-harfbuzz-v1'
MAX_TEXT_CHARS = 6 * 1024 * 1024
MAX_SHAPE_CHARS = 512
MAX_LAYOUT_LINES = 20000
_SOURCE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
_FONT_PINS = {
    'Latin': ('DejaVuSans.ttf', 759720, 'ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280',
              'DejaVuSans-LICENSE.txt', '63d3ba759d12804c5b31a9d5940d855c1820d1f5999e6b0872eb1c7ff045fbc9'),
    'Bengali': ('Lohit-Bengali.ttf', 131568, '403ab40ccdc302a38c85c9dfeb2bd5909d8d86e608b9c8417cd691154b68666f',
                'Lohit-Bengali-LICENSE.txt', '5716ba3f17050a0f669ab282776393bfeb9360140ff5191f3c6b348369267082'),
}


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Document export cancelled')


@lru_cache(maxsize=1)
def _runtime():
    try:
        import reportlab
        import uharfbuzz
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        raise ValueError('The pinned PDF shaping runtime is unavailable') from None
    if (reportlab.Version != '5.1.0' or uharfbuzz.__version__ != '0.57.0'
            or uharfbuzz.version_string() != '15.0.0'):
        raise ValueError('The pinned PDF shaping runtime differs')
    root = resources.files(__package__).joinpath('fonts')
    manifest = json.loads(root.joinpath('manifest.json').read_text(encoding='utf-8'))
    expected = {'version': 1, 'fonts': {
        role: dict(zip(('filename', 'size_bytes', 'sha256', 'license_filename', 'license_sha256'), pins))
        for role, pins in _FONT_PINS.items()
    }}
    if manifest != expected:
        raise ValueError('The pinned PDF font manifest differs')
    fonts = {}
    for role, (filename, size, digest, notice, notice_digest) in _FONT_PINS.items():
        resource = root.joinpath(filename)
        data = resource.read_bytes()
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('The pinned PDF font bytes differ')
        if hashlib.sha256(root.joinpath(notice).read_bytes()).hexdigest() != notice_digest:
            raise ValueError('The pinned PDF font notice differs')
        name = 'Tulshe' + role + '-' + digest[:16]
        with resources.as_file(resource) as path:
            font = TTFont(name, str(path), shapable=True)
        if not font.shapable:
            raise ValueError('PDF font shaping is unavailable')
        pdfmetrics.registerFont(font)
        fonts[role] = font
    profile = {
        'profile': PROFILE,
        'reportlab_version': reportlab.Version,
        'uharfbuzz_version': uharfbuzz.__version__,
        'harfbuzz_version': uharfbuzz.version_string(),
        'scripts': ['Bengali', 'Latin'],
        'font_sha256': {role: pins[2] for role, pins in _FONT_PINS.items()},
        'font_names': {role: font.fontName for role, font in fonts.items()},
        'logical_text_policy': 'pdf-actualtext-utf16be-v1',
        'unsupported_script_policy': 'visible-unicode-escape-v1',
        'source_sha256': _SOURCE_SHA256,
    }
    return fonts, profile


def renderer_profile():
    """Return the actual loaded renderer identity, never mounted-code guesses."""
    return json.loads(json.dumps(_runtime()[1]))


def _checked_text(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
        raise ValueError('PDF text exceeds its bounded text size')
    try:
        text.encode('utf-8')
    except UnicodeError:
        raise ValueError('PDF text requires valid Unicode') from None
    return text


@dataclass(frozen=True)
class _Run:
    role: str
    text: str
    original_positions: tuple[int, ...]


def _runs(text):
    fonts, _ = _runtime()
    result = []
    shown_chars, positions = [], []
    active = None
    previous = 'Latin'
    for index, char in enumerate(text):
        code = ord(char)
        name = unicodedata.name(char, '')
        category = unicodedata.category(char)
        bengali = '\u0980' <= char <= '\u09ff' or char in '\u0964\u0965'
        if char in '\u200c\u200d':
            role = previous if previous == 'Bengali' else None
        elif bengali:
            role = 'Bengali'
        elif (32 <= code <= 126 or 'LATIN' in name or category[0] in 'PZ'
              or category[0] == 'M' and previous == 'Latin' and code < 0x370):
            role = 'Latin'
        else:
            role = None
        if char == '\t':
            role, shown = 'Latin', '    '
        elif role and code in fonts[role].face.charWidths:
            shown = char
        else:
            role = 'Latin'
            shown = ('\\u%04x' if code <= 0xffff else '\\U%08x') % code
        if role != active:
            if active:
                result.append(_Run(active, ''.join(shown_chars), tuple(positions)))
            active, shown_chars, positions = role, [], []
        shown_chars.append(shown)
        positions.extend([index] * len(shown))
        if char not in ' \t':
            previous = role
    if active:
        result.append(_Run(active, ''.join(shown_chars), tuple(positions)))
    return result


def _shape(run, font_size):
    from reportlab.pdfbase.ttfonts import shapeStr
    font = _runtime()[0][run.role]
    shaped = shapeStr(run.text, font.fontName, font_size, force=True)
    width = sum(row.x_advance for row in shaped.__shapeData__) * font_size / 1000
    return font.fontName, shaped, width


def _width(text, font_size):
    return sum(_shape(run, font_size)[2] for run in _runs(text))


def _safe_boundary(text, index):
    return index == len(text) or (
        not unicodedata.category(text[index]).startswith('M')
        and text[index] not in '\u200c\u200d'
        and text[index - 1] not in '\u09cd\u200c\u200d')


def _boundaries(text, font_size):
    """Intersect shaped clusters with marks, viramas and joiner protection."""
    values = {len(text)}
    for run in _runs(text):
        shaped = _shape(run, font_size)[1]
        values.update(run.original_positions[row.cluster] for row in shaped.__shapeData__)
    return sorted(index for index in values if index > 0 and _safe_boundary(text, index))


def _chunk_end(text, start):
    end = min(start + MAX_SHAPE_CHARS, len(text))
    while end < len(text) and not _safe_boundary(text, end):
        end += 1
        if end - start > MAX_SHAPE_CHARS * 4:
            raise ValueError('A single PDF text cluster exceeds the bounded shaping size')
    return end


def wrap_lines(text, width, font_size=9, *, cancelled=lambda: False):
    """Wrap logical text; soft breaks never divide a shaped Bengali cluster.

    Returned strings keep original logical characters. Unsupported glyphs are
    visibly escaped only when drawn, while ActualText retains original text.
    Explicit CR/LF boundaries become PDF line breaks, as in the existing export.
    """
    _checked_text(text)
    if (isinstance(width, bool) or not isinstance(width, (int, float)) or not math.isfinite(width) or width <= 0
            or isinstance(font_size, bool) or not isinstance(font_size, (int, float))
            or not math.isfinite(font_size) or not 1 <= font_size <= 100):
        raise ValueError('PDF text layout dimensions are invalid')
    _check(cancelled)
    lines = []
    def append(line):
        if len(lines) >= MAX_LAYOUT_LINES:
            raise ValueError('PDF text exceeds its bounded line layout')
        lines.append(line)
    for explicit in re.split(r'\r\n|\r|\n', text):
        first_line = len(lines)
        current = ''
        for token in re.findall(r'\s+|\S+', explicit):
            _check(cancelled)
            if len(current) + len(token) <= MAX_SHAPE_CHARS and _width(current + token, font_size) <= width:
                current += token
                continue
            if current:
                append(current)
                current = ''
            position = 0
            while position < len(token):
                _check(cancelled)
                chunk_end = _chunk_end(token, position)
                chunk = token[position:chunk_end]
                if chunk_end == len(token) and _width(chunk, font_size) <= width:
                    current = chunk
                    break
                options = _boundaries(chunk, font_size)
                low, high = 0, len(options)
                while low < high:
                    middle = (low + high) // 2
                    if _width(chunk[:options[middle]], font_size) <= width:
                        low = middle + 1
                    else:
                        high = middle
                if not low:
                    raise ValueError('A single PDF text cluster exceeds the line width')
                end = options[low - 1]
                append(chunk[:end])
                position += end
        if current or len(lines) == first_line:
            append(current)
    return lines


class TextBlock(Flowable):
    """Page-splittable shaped text, with one logical ActualText span per line."""
    def __init__(self, text, font_size=9, leading=None, *, cancelled=lambda: False,
                 space_before=0, space_after=7, _lines=None, _line_width=None):
        super().__init__()
        self.text = _checked_text(text)
        self.font_size = font_size
        self.leading = max(float(leading or font_size * 1.8), font_size * 1.8)
        self.cancelled = cancelled
        self.spaceBefore, self.spaceAfter = space_before, space_after
        self._lines, self._line_width = _lines, _line_width

    def wrap(self, availWidth, availHeight):
        _check(self.cancelled)
        if self._lines is None:
            self._lines = wrap_lines(self.text, availWidth, self.font_size, cancelled=self.cancelled)
            self._line_width = availWidth
        elif self._line_width != availWidth:
            raise ValueError('A split PDF text block changed its layout width')
        self.width, self.height = availWidth, len(self._lines) * self.leading
        return self.width, self.height

    def split(self, availWidth, availHeight):
        self.wrap(availWidth, availHeight)
        count = int(availHeight // self.leading)
        if count < 1:
            return []
        if count >= len(self._lines):
            return [self]
        def part(lines, before, after):
            return TextBlock('', self.font_size, self.leading, cancelled=self.cancelled,
                             space_before=before, space_after=after, _lines=lines, _line_width=availWidth)
        return [part(self._lines[:count], self.spaceBefore, 0), part(self._lines[count:], 0, self.spaceAfter)]

    def draw(self):
        y = self.height - self.leading + max(2, self.font_size * .4)
        for line in self._lines:
            _check(self.cancelled)
            encoded = line.encode('utf-16-be').hex().upper()
            self.canv.addLiteral('/Span << /ActualText <FEFF' + encoded + '> >> BDC')
            try:
                x = 0
                for run in _runs(line):
                    font, shaped, width = _shape(run, self.font_size)
                    text = self.canv.beginText(x, y)
                    text.setFont(font, self.font_size)
                    text.textOut(shaped)
                    self.canv.drawText(text)
                    x += width
            finally:
                self.canv.addLiteral('EMC')
            y -= self.leading
