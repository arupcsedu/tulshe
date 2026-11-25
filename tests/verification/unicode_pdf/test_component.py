"""Independent original-input assertions, without duplicating shape/layout code."""
from pathlib import Path
import hashlib

import pytest

from .vectors import EXPECTED_FONTS, NO_SPACE_BOUNDARY, VECTORS


def test_profile_binds_exact_runtime_fonts_and_loaded_component():
    from services.workers.media import pdf_text
    profile = pdf_text.renderer_profile()
    assert profile['profile'] == 'bengali-latin-harfbuzz-v1'
    assert profile['reportlab_version'] == '5.1.0'
    assert profile['uharfbuzz_version'] == '0.57.0'
    assert profile['harfbuzz_version'] == '15.0.0'
    assert profile['scripts'] == ['Bengali', 'Latin']
    assert profile['font_sha256'] == {'Latin': EXPECTED_FONTS['latin']['sha256'],
                                    'Bengali': EXPECTED_FONTS['bengali']['sha256']}
    assert profile['logical_text_policy'] == 'pdf-actualtext-utf16be-v1'
    assert profile['unsupported_script_policy'] == 'visible-unicode-escape-v1'
    assert profile['source_sha256'] == hashlib.sha256(Path(pdf_text.__file__).read_bytes()).hexdigest()


@pytest.mark.parametrize('name,text', VECTORS, ids=[row[0] for row in VECTORS])
def test_wide_line_preserves_each_original_logical_character(name, text):
    from services.workers.media.pdf_text import wrap_lines
    assert wrap_lines(text, 1480, 18) == [text]


@pytest.mark.parametrize('atom', ['ক্ষি', 'র্ক', 'জ্ঞা', 'ক্\u200dষ', 'ক্\u200cষ'])
def test_narrow_soft_wrap_never_divides_an_authored_indivisible_cluster(atom):
    from services.workers.media.pdf_text import wrap_lines
    text = atom * 37
    lines = wrap_lines(text, 95, 18)
    assert len(lines) > 1 and ''.join(lines) == text
    # The independently authored atom is the oracle, not renderer cluster data.
    assert all(line and len(line) % len(atom) == 0 and line == atom * (len(line) // len(atom)) for line in lines)


def test_no_space_script_transition_and_old_chunk_boundary_preserve_input():
    from services.workers.media.pdf_text import wrap_lines
    assert ''.join(wrap_lines(NO_SPACE_BOUNDARY, 115, 18)) == NO_SPACE_BOUNDARY
    atom = 'ক্ষি'
    text = atom * 1701  # 6,804 code points cross the former 6,000-character cut.
    lines = wrap_lines(text, 180, 9)
    assert ''.join(lines) == text
    assert all(line == atom * (len(line) // len(atom)) for line in lines)


def test_explicit_crlf_cr_and_lf_boundaries_keep_logical_lines():
    from services.workers.media.pdf_text import wrap_lines
    assert wrap_lines('কর্ম\r\nLatin\rজ্ঞান\nশেষ', 200, 12) == ['কর্ম', 'Latin', 'জ্ঞান', 'শেষ']


@pytest.mark.parametrize('width,size', [(0, 9), (-1, 9), (float('inf'), 9),
    (float('nan'), 9), (True, 9), (100, 0), (100, 101), (100, float('nan'))])
def test_invalid_layout_dimensions_are_rejected(width, size):
    from services.workers.media.pdf_text import wrap_lines
    with pytest.raises(ValueError):
        wrap_lines('ক্ষি', width, size)


def test_oversized_invalid_unicode_and_unfittable_cluster_are_rejected():
    from services.workers.media.pdf_text import MAX_TEXT_CHARS, TextBlock, wrap_lines
    with pytest.raises(ValueError):
        TextBlock('x' * (MAX_TEXT_CHARS + 1))
    with pytest.raises(ValueError):
        TextBlock('\ud800')
    with pytest.raises(ValueError):
        wrap_lines('ক্ষি', 1, 18)


def test_cancel_before_and_during_layout_stops_bounded_work():
    from services.workers.media.pdf_text import TextBlock, wrap_lines
    with pytest.raises(InterruptedError):
        TextBlock('জ্ঞান', cancelled=lambda: True).wrap(200, 200)
    calls = []
    def cancelled():
        calls.append(1)
        return len(calls) >= 3
    with pytest.raises(InterruptedError):
        wrap_lines('কর্ম শিক্ষা জ্ঞান ' * 50, 100, 9, cancelled=cancelled)
    assert len(calls) == 3


def test_split_requires_same_width_and_preserves_all_original_lines():
    from services.workers.media.pdf_text import TextBlock
    text = '\n'.join(f'{index:03d} কর্ম ও জ্ঞান' for index in range(20))
    block = TextBlock(text, 12, 24)
    _, total = block.wrap(220, 70)
    assert total > 70
    pieces = block.split(220, 70)
    assert len(pieces) == 2
    assert sum(piece.wrap(220, 10000)[1] for piece in pieces) == total
    with pytest.raises(ValueError):
        pieces[0].wrap(219, 10000)


def test_cancel_during_real_document_render_preserves_old_output_and_removes_staging(tmp_path):
    from services.workers.media.documents import pdf
    target = tmp_path / 'cancelled.pdf'
    target.write_bytes(b'previous-owned-output')
    calls = []
    def cancelled():
        calls.append(1)
        return len(calls) >= 12
    with pytest.raises(InterruptedError):
        pdf({'title': 'Original component rendering fixture', 'summary': 'ক্ষুদ্র জ্ঞান ' * 80,
             'sources': [], 'claims': []}, target, cancelled=cancelled)
    assert target.read_bytes() == b'previous-owned-output'
    assert not list(tmp_path.glob('.research-pdf-*'))


def test_report_byte_limit_precedes_any_output_replacement(tmp_path):
    from services.workers.media.documents import MAX_REPORT_BYTES, pdf
    target = tmp_path / 'oversized.pdf'
    target.write_bytes(b'previous-owned-output')
    with pytest.raises(ValueError):
        pdf({'title': 'Original size-limit fixture', 'summary': 'x' * (MAX_REPORT_BYTES + 1),
             'claims': [], 'sources': []}, target)
    assert target.read_bytes() == b'previous-owned-output'
    assert not list(tmp_path.glob('.research-pdf-*'))
