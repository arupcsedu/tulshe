"""Finite production component calls, plus an intentionally unshaped control."""
from pathlib import Path

from .vectors import NEGATIVE_TEXT, VECTORS

UNSUPPORTED_LOGICAL = 'Unsupported🙂漢字אב'
UNSUPPORTED_VISIBLE = r'Unsupported\U0001f642\u6f22\u5b57\u05d0\u05d1'


def render(scratch, font_paths):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate
    from services.workers.media.pdf_text import TextBlock, renderer_profile
    scratch = Path(scratch)
    profile = renderer_profile()
    logical = [*VECTORS, ('shaping-negative-reference', NEGATIVE_TEXT),
               ('unsupported-fallback', UNSUPPORTED_LOGICAL)]
    positive = scratch / 'component.pdf'
    canvas = Canvas(str(positive), pagesize=(1500, 90), invariant=1,
        pageCompression=1, initialFontName=profile['font_names']['Latin'])
    for ident, text in logical:
        block = TextBlock(text, 18, 36, space_after=0)
        _, height = block.wrap(1440, 80)
        assert height <= 40, 'The fixed-width visual vector must remain a single line'
        block.drawOn(canvas, 30, 25)
        canvas.showPage()
    canvas.save()
    # This deliberately bypasses shaping. Its logical input is identical, but
    # its visible glyph order/positions must fail the independent comparison.
    control_font = 'IndependentUnshapedBengali'
    pdfmetrics.registerFont(TTFont(control_font, str(font_paths['Bengali']), shapable=False))
    control = scratch / 'unshaped-control.pdf'
    canvas = Canvas(str(control), pagesize=(1500, 90), invariant=1,
        pageCompression=1, initialFontName=profile['font_names']['Latin'])
    canvas.setFont(control_font, 18)
    canvas.drawString(30, 40, NEGATIVE_TEXT)
    canvas.showPage()
    canvas.save()
    pagination = scratch / 'pagination.pdf'
    lines = [f'LINE_{index:03d} ক্ষুদ্র জ্ঞান ও কর্ম' for index in range(37)]
    SimpleDocTemplate(str(pagination), pagesize=(240, 180), leftMargin=12,
        rightMargin=12, topMargin=12, bottomMargin=12,
        initialFontName=profile['font_names']['Latin']).build([
            TextBlock('\n'.join(lines), 12, 24, space_after=0)])
    return {'profile': profile, 'logical_vectors': logical,
            'reference_vectors': [*VECTORS, ('shaping-negative-reference', NEGATIVE_TEXT),
                                  ('unsupported-fallback', UNSUPPORTED_VISIBLE)],
            'positive_pdf': str(positive), 'unshaped_pdf': str(control),
            'pagination_pdf': str(pagination), 'pagination_lines': lines}
