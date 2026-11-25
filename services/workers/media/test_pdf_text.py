"""Pure file/CPU renderer checks: no API application, DB, model or network."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import unicodedata

import pytest

from . import documents, pdf_text

BENGALI = 'বাংলা ভাষা শিক্ষা গবেষণা ক্ষুদ্র জ্ঞান যুক্ত শক্তি কর্ম শ্রদ্ধা কি কী কু কূ কে কৈ কো কৌ ০১২৩।'
MIXED = BENGALI + ' café résumé Latinবাংলা2026 ক্\u200dষ ক্\u200cষ'


@pytest.fixture(autouse=True)
def fresh_runtime():
    runtime = pdf_text._runtime
    runtime.cache_clear()
    yield
    runtime.cache_clear()


def report(text=MIXED):
    return {'title': 'বাংলা গবেষণা · Latin', 'summary': text, 'coverage': 'partial',
            'completion_reason': 'local_excerpts', 'claims': [{'text': text, 'source_ids': ['source_1']}],
            'sources': [{'id': 'source_1', 'title': 'Original <script> notes',
                'url': 'workspace-text:asset_original#bytes=0-100', 'retrieved_at': '2026-11-25T00:00:00Z',
                'passage': text, 'digest': hashlib.sha256(text.encode()).hexdigest()}]}


def extract(path):
    return subprocess.run(['/usr/bin/pdftotext', '-enc', 'UTF-8', '-nopgbrk', str(path), '-'],
                          capture_output=True, check=True, timeout=10).stdout.decode('utf-8')


def test_loaded_profile_is_pinned_and_detached():
    profile = pdf_text.renderer_profile()
    assert profile['profile'] == 'bengali-latin-harfbuzz-v1'
    assert (profile['reportlab_version'], profile['uharfbuzz_version'], profile['harfbuzz_version']) == ('5.1.0', '0.57.0', '15.0.0')
    assert profile['scripts'] == ['Bengali', 'Latin']
    assert profile['logical_text_policy'] == 'pdf-actualtext-utf16be-v1'
    assert profile['unsupported_script_policy'] == 'visible-unicode-escape-v1'
    profile['font_sha256'].clear()
    assert len(pdf_text.renderer_profile()['font_sha256']) == 2


@pytest.mark.parametrize('fault', ['font', 'notice', 'manifest', 'missing'])
def test_font_resource_failure_is_closed(tmp_path, monkeypatch, fault):
    root = Path(pdf_text.__file__).parent
    shutil.copytree(root/'fonts', tmp_path/'fonts')
    if fault == 'font': (tmp_path/'fonts/Lohit-Bengali.ttf').write_bytes(b'not a reviewed font')
    elif fault == 'notice': (tmp_path/'fonts/DejaVuSans-LICENSE.txt').write_text('changed')
    elif fault == 'missing': (tmp_path/'fonts/DejaVuSans.ttf').unlink()
    else:
        path = tmp_path/'fonts/manifest.json';value = json.loads(path.read_text());value['version'] = 2
        path.write_text(json.dumps(value))
    monkeypatch.setattr(pdf_text.resources, 'files', lambda package: tmp_path)
    with pytest.raises((ValueError, OSError)):
        pdf_text.renderer_profile()


@pytest.mark.parametrize('library', ['reportlab', 'uharfbuzz', 'harfbuzz'])
def test_wrong_runtime_version_is_closed(monkeypatch, library):
    import reportlab, uharfbuzz
    if library == 'reportlab': monkeypatch.setattr(reportlab, 'Version', '0.0')
    elif library == 'uharfbuzz': monkeypatch.setattr(uharfbuzz, '__version__', '0.0')
    else: monkeypatch.setattr(uharfbuzz, 'version_string', lambda: '0.0')
    with pytest.raises(ValueError, match='runtime differs'):
        pdf_text.renderer_profile()


def test_missing_shaper_is_closed(monkeypatch):
    import builtins
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name == 'uharfbuzz': raise ImportError('unavailable')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    with pytest.raises(ValueError, match='runtime is unavailable'):
        pdf_text.renderer_profile()


@pytest.mark.parametrize('text', [
    BENGALI*5, 'ক্ষিশিক্ষাবাংলা'*25, 'Latinবাংলা2026'*20,
    'ক্\u200dষক্\u200cষ'*25, 'cafe\u0301'*45, 'র্ক্ষ'*40,
])
def test_narrow_wrap_keeps_logical_text_and_indivisible_clusters(text):
    lines = pdf_text.wrap_lines(text, 130, 14)
    assert len(lines) > 1 and ''.join(lines) == text
    assert all(pdf_text._width(line, 14) <= 130.00001 for line in lines)
    assert all(not unicodedata.category(line[0]).startswith('M') and line[0] not in '\u200c\u200d' for line in lines)
    assert all(line[-1] not in '\u09cd\u200c\u200d' for line in lines)


def test_existing_hard_breaks_tabs_and_spaces_remain_logical():
    lines = pdf_text.wrap_lines('বাংলা\tLatin\r\n\r\n  শিক্ষা  \n', 500, 12)
    assert lines == ['বাংলা\tLatin', '', '  শিক্ষা  ', '']


@pytest.mark.parametrize('width,size', [(0,9), (-1,9), (True,9), (float('inf'),9), (100,0), (100,101), (100,float('nan'))])
def test_invalid_layout_dimensions_are_rejected(width, size):
    with pytest.raises(ValueError): pdf_text.wrap_lines('বাংলা', width, size)


def test_unqualified_scripts_have_visible_escapes_but_logical_text_is_retained():
    text = '漢字 العربية 🎵'
    runs = pdf_text._runs(text)
    assert all(run.role == 'Latin' for run in runs)
    shown = ''.join(run.text for run in runs)
    assert '\\u6f22' in shown and '\\u0627' in shown and '\\U0001f3b5' in shown
    assert ''.join(pdf_text.wrap_lines(text, 90, 12)) == text


def test_invalid_unicode_is_rejected():
    with pytest.raises(ValueError, match='valid Unicode'):
        pdf_text.wrap_lines('\ud800', 100)


def test_large_no_space_input_shapes_only_bounded_windows(monkeypatch):
    original = pdf_text._shape;lengths = []
    def observed(run, size):
        lengths.append(len(run.text));return original(run, size)
    monkeypatch.setattr(pdf_text, '_shape', observed)
    text = 'abcdefghij'*1000
    assert ''.join(pdf_text.wrap_lines(text, 420, 9)) == text
    assert max(lengths) <= pdf_text.MAX_SHAPE_CHARS


def test_huge_indivisible_joiner_cluster_fails_bounded():
    with pytest.raises(ValueError, match='bounded shaping size'):
        pdf_text.wrap_lines('ক্\u200d'*1000, 100)


def test_single_cluster_cannot_overflow_line_silently():
    with pytest.raises(ValueError, match='cluster exceeds the line width'):
        pdf_text.wrap_lines('ক্ষি', .01, 18)


def test_layout_line_bound_is_enforced(monkeypatch):
    monkeypatch.setattr(pdf_text, 'MAX_LAYOUT_LINES', 2)
    with pytest.raises(ValueError, match='bounded line layout'):
        pdf_text.wrap_lines('one\ntwo\nthree', 300)


def test_cancellation_is_checked_during_wrapping():
    calls = 0
    def cancelled():
        nonlocal calls
        calls += 1
        return calls > 3
    with pytest.raises(InterruptedError):
        pdf_text.wrap_lines('ক্ষিশিক্ষাবাংলা'*200, 100, cancelled=cancelled)
    assert calls == 4


def test_block_page_split_preserves_order_and_cluster_boundaries():
    block = pdf_text.TextBlock('ক্ষিশিক্ষাবাংলা'*40+'Latinবাংলা2026', 18, 32, space_before=12)
    width, height = block.wrap(140, 2000)
    first, remaining = block.split(140, 100)
    assert ''.join(first._lines + remaining._lines) == block.text
    assert first.spaceBefore == 12 and first.spaceAfter == 0 and remaining.spaceBefore == 0
    assert first.wrap(140,100)[1] <= 100 and height > 100


def test_actual_pdf_recovers_bengali_and_latin_and_embeds_only_pinned_fonts(tmp_path):
    path = tmp_path/'report.pdf';original = report()
    mime, metadata = documents.export(original, 'pdf', path)
    assert mime == 'application/pdf' and metadata['pdf_renderer_profile'] == pdf_text.renderer_profile()
    assert metadata['complete_provenance'] and metadata['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    text = extract(path);human = text.split('Complete report and provenance')[0]
    assert MIXED in human.replace('\n','') and BENGALI in human.replace('\n','') and '<script>' in human
    assert '\\u09' not in human and '\ufffd' not in human and not any('\ue000' <= char <= '\uf8ff' for char in human)
    fonts = subprocess.run(['/usr/bin/pdffonts',str(path)],capture_output=True,check=True,timeout=10).stdout.decode()
    assert 'Lohit-Bengali' in fonts and 'DejaVuSans' in fonts and 'Helvetica' not in fonts
    assert all('yes yes yes' in row for row in fonts.splitlines()[2:] if row.strip())
    assert not list(tmp_path.glob('.research-pdf-*'))


def test_actual_pdf_splits_long_clustered_text_across_pages(tmp_path):
    text = 'ক্ষিশিক্ষাবাংলা'*1000
    path = tmp_path/'pages.pdf';documents.export(report(text), 'pdf', path)
    extracted = extract(path).split('Coverage:')[1].split('Evidence')[0]
    assert 'ক্ষিশিক্ষাবাংলা'*20 in extracted.replace('\n','')
    info = subprocess.run(['/usr/bin/pdfinfo',str(path)],capture_output=True,check=True,timeout=10).stdout.decode()
    count = int(next(row.split(':')[1] for row in info.splitlines() if row.startswith('Pages:')))
    assert 1 < count <= 250


@pytest.mark.parametrize('failure', ['page', 'byte', 'draw-cancel'])
def test_failed_pdf_keeps_existing_output_and_removes_exact_staging(tmp_path, monkeypatch, failure):
    path = tmp_path/'report.pdf';path.write_bytes(b'previous complete output')
    cancelled = [False]
    if failure == 'page': monkeypatch.setattr(documents, 'MAX_PDF_PAGES', 1)
    elif failure == 'byte': monkeypatch.setattr(documents, 'MAX_PDF_BYTES', 100)
    else:
        original = pdf_text.TextBlock.draw
        def draw(block):
            original(block);cancelled[0] = True
        monkeypatch.setattr(pdf_text.TextBlock, 'draw', draw)
    with pytest.raises((ValueError, InterruptedError)):
        documents.export(report(MIXED*30), 'pdf', path, lambda:cancelled[0])
    assert path.read_bytes() == b'previous complete output'
    assert not list(tmp_path.glob('.research-pdf-*'))


@pytest.mark.parametrize('fmt', ['md','html'])
def test_other_document_formats_do_not_load_shaper_or_advertise_pdf_profile(tmp_path, monkeypatch, fmt):
    monkeypatch.setattr(pdf_text, '_runtime', lambda: (_ for _ in ()).throw(AssertionError('unexpected shaping')))
    path = tmp_path/('report.'+fmt);_, metadata = documents.export(report(), fmt, path)
    assert 'pdf_renderer_profile' not in metadata and MIXED in path.read_text()
