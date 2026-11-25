"""Explicitly released offline Unicode PDF component and visual campaign."""
from __future__ import annotations

from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[3]


def fingerprint(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def isolated_environment(folder, scratch):
    allowed = {'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'TZ', 'PLAYWRIGHT_BROWSERS_PATH'}
    environment = {key: value for key, value in os.environ.items() if key in allowed}
    environment.update(TULSHE_UNICODE_PDF_EXECUTION_RELEASE='1',
        DATABASE_URL='postgresql://unicode_pdf:disabled@127.0.0.1:1/never_connect',
        TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(folder / 'unused-data'),
        TULSHE_CRYPTO_KEYRING_FILE=str(folder / 'unused-keys.json'), TULSHE_OBJECT_ENCRYPTION='1',
        CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
        PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1',
        NODE_DISABLE_COMPILE_CACHE='1', PWTEST_CACHE_DIR=str(folder / 'playwright-transform-cache'),
        TMPDIR=str(scratch / 'tmp'), TULSHE_PLAINTEXT_TMPDIR=str(scratch))
    return environment


def actual_text_spans(path):
    """Boundedly inspect this owned fixture PDF, independent of Poppler bidi.

    This is a narrow inspector for the renderer's ASCII85/Flate content streams,
    not a general PDF parser. Unsupported RTL extraction is outside this profile,
    while its original logical ActualText metadata must still remain exact.
    """
    path = Path(path)
    assert path.stat().st_size <= 16 * 1024 * 1024
    raw, result, total, streams = path.read_bytes(), [], 0, 0
    for match in re.finditer(rb'stream\r?\n(.*?)endstream', raw, flags=re.S):
        streams += 1
        assert streams <= 128
        data = match.group(1).strip(b'\r\n')
        header = raw[max(0, match.start() - 200):match.start()]
        try:
            if b'ASCII85Decode' in header:
                data = base64.a85decode(data, adobe=True)
            decoder = zlib.decompressobj()
            decoded = decoder.decompress(data, 4 * 1024 * 1024 + 1)
            assert len(decoded) <= 4 * 1024 * 1024 and decoder.eof
        except (ValueError, zlib.error):
            continue
        total += len(decoded)
        assert total <= 16 * 1024 * 1024
        for encoded in re.findall(rb'/ActualText\s*<FEFF([0-9a-fA-F]*)>', decoded):
            assert len(encoded) <= 1024 * 1024
            result.append(bytes.fromhex(encoded.decode('ascii')).decode('utf-16-be'))
    return result


def main():
    if os.environ.get('TULSHE_UNICODE_PDF_EXECUTION_RELEASE') != '1':
        raise RuntimeError('Explicit reviewed Unicode PDF component release required')
    os.umask(0o077)
    from tests.verification.workspace_documents.support import source_snapshot
    from tests.verification.cpu_http_model.support import resolve_node, stop
    from tests.verification.account_export_envelope.support import ProcessSampler
    from .vectors import EXPECTED_FONTS
    nonce = secrets.token_hex(12)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder = ROOT / '.data/unicode-pdf/verification' / (stamp + '-' + nonce)
    for parent in [folder, *folder.parents]:
        if parent == ROOT:
            break
        if parent.is_symlink():
            raise RuntimeError('Component custody cannot traverse symlinks')
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    scratch = Path('/dev/shm') / ('qa-unicode-pdf-' + nonce)
    scratch.mkdir(mode=0o700, exist_ok=False)
    try:
        (scratch / 'tmp').mkdir(mode=0o700)
        environment = isolated_environment(folder, scratch)
        os.environ.clear()
        os.environ.update(environment)
        before = source_snapshot()
        result = {'passed': False, 'scope': 'Offline Bengali/Latin component rendering only; no model, GPU, provider, human or production quality qualification.',
            'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'started_at': datetime.now(timezone.utc).isoformat(), 'source_before': before,
            'model_calls': 0, 'gpu_calls': 0, 'provider_calls': 0, 'database_connections': 0,
            'owned_ram_scratch': str(scratch)}
        processes, logs = [], []
        sampler = ProcessSampler()
        sampler.start()
    except BaseException:
        shutil.rmtree(scratch)
        raise
    phase = 'preflight'
    try:
        node = resolve_node()
        tools = {}
        for name in ('pdftotext', 'pdffonts', 'pdftoppm'):
            path = shutil.which(name)
            if not path:
                raise RuntimeError('The cached local inspection tool is missing: ' + name)
            path = str(Path(path).resolve())
            version = subprocess.run([path, '-v'], capture_output=True, text=True, timeout=5, check=True)
            tools[name] = {'path': path, 'sha256': fingerprint(path),
                           'version': (version.stdout + version.stderr).strip()}
        font_root = ROOT / 'services/workers/media/fonts'
        fonts = {}
        for role, key in [('Latin', 'latin'), ('Bengali', 'bengali')]:
            path = font_root / EXPECTED_FONTS[key]['basename']
            if path.is_symlink() or fingerprint(path) != EXPECTED_FONTS[key]['sha256']:
                raise RuntimeError('The independently pinned font differs')
            fonts[role] = {'path': str(path), 'sha256': fingerprint(path)}
        result['tools'] = tools
        result['node'] = {'path': str(node), 'sha256': fingerprint(node), 'version': 'v22.23.5'}
        result['font_inputs'] = fonts
        result['python'] = {'path': sys.executable, 'binary_sha256': fingerprint(Path(sys.executable).resolve()),
                            'version': sys.version}
        executed = []
        approved_executables = {str(node), sys.executable,
            *[value['path'] for value in tools.values()], shutil.which('git')}
        def audit(event, arguments):
            if event in {'socket.connect', 'socket.bind', 'socket.getaddrinfo'}:
                raise AssertionError('The offline PDF component cannot open a network or database connection')
            if event == 'subprocess.Popen':
                executable, command = arguments[:2]
                if str(executable) not in approved_executables and str(executable) != 'git':
                    raise AssertionError('The PDF component attempted an undeclared executable')
                executed.append(list(command) if isinstance(command, (list, tuple)) else [str(command)])
        sys.addaudithook(audit)
        result['executed_commands'] = executed

        def launch(role, command, timeout):
            output = (folder / (role + '.log')).open('w')
            logs.append(output)
            process = subprocess.Popen(command, cwd=ROOT, env=environment, stdout=output,
                stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            sampler.add(role, process)
            try:
                return process.wait(timeout=timeout)
            finally:
                stop(process)

        phase = 'independent-component-tests'
        xml = folder / 'component.xml'
        code = launch('component', [sys.executable, '-B', '-m', 'pytest', '-q',
            'tests/verification/unicode_pdf/test_component.py', '--junitxml=' + str(xml),
            '--basetemp=' + str(scratch / 'pytest')], 150)
        suites = list(ET.parse(xml).getroot().iter('testsuite'))
        counts = {name: sum(int(row.attrib.get(name, 0)) for row in suites)
                  for name in ('tests', 'failures', 'errors', 'skipped')}
        result['component_tests'] = counts
        result['junit_sha256'] = fingerprint(xml)
        if code or not counts['tests'] or any(counts[name] for name in ('failures', 'errors', 'skipped')):
            raise AssertionError('The finite independent component checks did not pass')
        phase = 'production-component-pdf'
        from .render import render
        rendered = render(scratch, {key: value['path'] for key, value in fonts.items()})
        result['renderer_profile'] = rendered['profile']
        import reportlab
        import uharfbuzz
        from uharfbuzz import _harfbuzz
        from reportlab.pdfbase import ttfonts
        import PIL
        from PIL import _imaging
        result['dependency_closure'] = {
            'reportlab_version': reportlab.Version, 'reportlab_ttfonts_sha256': fingerprint(ttfonts.__file__),
            'uharfbuzz_version': uharfbuzz.__version__, 'harfbuzz_version': uharfbuzz.version_string(),
            'uharfbuzz_extension_sha256': fingerprint(_harfbuzz.__file__),
            'pillow_version': PIL.__version__, 'pillow_extension_sha256': fingerprint(_imaging.__file__)}
        from .inspect_pdf import inspect_pdf
        result['pdf_inspection'] = inspect_pdf(rendered['positive_pdf'],
            supported_texts=[text for _, text in rendered['logical_vectors'][:-1]])
        extraction = subprocess.run([tools['pdftotext']['path'], '-enc', 'UTF-8', '-raw',
            rendered['positive_pdf'], '-'], capture_output=True, text=True, timeout=15, check=True).stdout
        pages = extraction.split('\f')
        if pages and not pages[-1].strip():
            pages.pop()
        assert len(pages) == len(rendered['logical_vectors'])
        assert actual_text_spans(rendered['positive_pdf']) == [text for _, text in rendered['logical_vectors']]
        assert all(page.strip('\r\n') == expected for page, (_, expected)
                   in zip(pages[:-1], rendered['logical_vectors'][:-1]))
        result['actualtext_original_logical_spans_exact'] = len(pages)
        result['supported_poppler_logical_pages_exact'] = len(pages) - 1
        result['unsupported_rtl_extraction'] = {
            'qualified': False, 'actualtext_original_exact': True,
            'poppler_text_sha256': hashlib.sha256(pages[-1].strip('\r\n').encode()).hexdigest(),
            'reason': 'RTL is outside the Bengali/Latin profile. Poppler may add bidi controls or reorder unsupported RTL text; original ActualText remains exact and the explicit visual escape fallback is compared separately.'}
        page_text = subprocess.run([tools['pdftotext']['path'], '-enc', 'UTF-8', '-raw',
            rendered['pagination_pdf'], '-'], capture_output=True, text=True, timeout=15, check=True).stdout
        assert 2 <= page_text.count('\f') <= 16
        positions = [page_text.index(line) for line in rendered['pagination_lines']]
        assert positions == sorted(positions)
        assert all(page_text.count(line) == 1 for line in rendered['pagination_lines'])
        result['pagination'] = {'pages': page_text.count('\f'), 'logical_lines_exact_once': len(positions)}
        phase = 'independent-chromium-reference'
        spec = {'root': str(ROOT), 'scratch': str(scratch), 'fonts': fonts,
                'vectors': rendered['reference_vectors'], 'result': str(folder / 'reference.json')}
        write_json(folder / 'reference-spec.json', spec)
        code = launch('reference', [str(node), str(Path(__file__).with_name('reference.mjs')),
                                   str(folder / 'reference-spec.json')], 60)
        reference = json.loads((folder / 'reference.json').read_text())
        assert code == 0 and reference['passed'] and not reference['unexpected_requests']
        result['chromium'] = {key: reference[key] for key in ('chromium_executable',
            'chromium_executable_sha256', 'chromium_version', 'playwright_version', 'unexpected_requests', 'text_rendering')}
        phase = 'independent-raster-comparison'
        for source, prefix in [(rendered['positive_pdf'], 'actual'), (rendered['unshaped_pdf'], 'unshaped')]:
            subprocess.run([tools['pdftoppm']['path'], '-r', '96', '-png', source,
                str(scratch / prefix)], capture_output=True, timeout=30, check=True)
        from .visual import compare, ink_crop, MINIMUM_COVERAGE, MAXIMUM_WIDTH_RATIO_ERROR, MAXIMUM_HEIGHT_ERROR, RADIUS
        from PIL import Image, ImageDraw
        actual_pages = sorted(scratch.glob('actual-*.png'), key=lambda value: int(value.stem.rsplit('-', 1)[1]))
        assert len(actual_pages) == len(reference['vectors'])
        metrics, strips = [], []
        visual_folder = folder / 'visual'
        visual_folder.mkdir(mode=0o700)
        for index, (actual, expected) in enumerate(zip(actual_pages, reference['vectors']), 1):
            expected_ink, actual_ink = ink_crop(expected['path']), ink_crop(actual)
            row, difference = compare(expected_ink, actual_ink)
            row.update(id=expected['id'], actual_png_sha256=fingerprint(actual),
                       reference_png_sha256=expected['sha256'])
            metrics.append(row)
            assert difference is not None, 'A positive vector produced no visible glyphs'
            shutil.copyfile(actual, visual_folder / f'actual-{index:02d}.png')
            shutil.copyfile(expected['path'], visual_folder / f'reference-{index:02d}.png')
            difference.save(visual_folder / f'difference-{index:02d}.png')
            row_height = max(difference.height, 50)
            strip = Image.new('RGB', (2020, row_height * 3 + 30), 'white')
            draw = ImageDraw.Draw(strip)
            draw.text((5, 4), expected['id'] + ' | independent DOM / actual PDF / blue-red difference', fill='black')
            strip.paste(Image.eval(expected_ink, lambda value: 255 - value).convert('RGB'), (5, 25))
            strip.paste(Image.eval(actual_ink, lambda value: 255 - value).convert('RGB'), (5, 25 + row_height))
            strip.paste(difference, (5, 25 + row_height * 2))
            strips.append(strip)
        negative_reference = reference['vectors'][-2]
        unshaped = next(scratch.glob('unshaped-*.png'))
        unshaped_result, _ = compare(ink_crop(negative_reference['path']), ink_crop(unshaped))
        blank_result, _ = compare(ink_crop(negative_reference['path']), None)
        result['negative_controls'] = {'unshaped_bengali': unshaped_result, 'blank_image': blank_result}
        result['visual_criteria'] = {'ink_threshold': 200, 'maximum_translation_px': 2,
            'ink_neighbourhood_px': RADIUS, 'minimum_symmetric_coverage': MINIMUM_COVERAGE,
            'maximum_width_ratio_error': MAXIMUM_WIDTH_RATIO_ERROR, 'maximum_height_error_px': MAXIMUM_HEIGHT_ERROR,
            'scaling_or_rotation_allowed': False}
        result['visual_vectors'] = metrics
        montage = Image.new('RGB', (2020, sum(row.height for row in strips)), 'white')
        y = 0
        for strip in strips:
            montage.paste(strip, (0, y)); y += strip.height
        montage.save(folder / 'visual-difference.png')
        result['visual_difference_sha256'] = fingerprint(folder / 'visual-difference.png')
        assert not unshaped_result['passed'] and not blank_result['passed']
        assert all(row['passed'] for row in metrics)
        result['passed'] = True
        phase = 'complete'
    except BaseException as error:
        result.update(passed=False, failure_phase=phase, error_class=type(error).__name__)
    finally:
        for process in reversed(processes):
            stop(process)
        for log in logs:
            log.close()
        result['process_sample'] = sampler.close()
        result['owned_descendants_cleanup'] = sampler.cleanup_owned_descendants()
        result['owned_children_stopped'] = all(process.poll() is not None for process in processes)
        for name in ('component.pdf', 'pagination.pdf', 'unshaped-control.pdf'):
            selected = scratch / name
            if selected.is_file():
                shutil.copyfile(selected, folder / name)
        result['scratch_disposal'] = {'exact_path': str(scratch), 'inspections_finished_before_disposal': True}
        shutil.rmtree(scratch)
        result['scratch_disposal']['removed'] = not scratch.exists()
        result['source_after'] = source_snapshot()
        result['source_unchanged'] = before == result['source_after']
        result['passed'] = bool(result['passed'] and result['source_unchanged']
            and result['owned_children_stopped'] and not result['owned_descendants_cleanup']['remaining_owned_pids']
            and result['scratch_disposal']['removed'])
        result['completed_at'] = datetime.now(timezone.utc).isoformat()
        write_json(folder / 'result.json', result)
        print(json.dumps({'passed': result['passed'], 'result': str(folder / 'result.json'),
                          'failure_phase': result.get('failure_phase')}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
