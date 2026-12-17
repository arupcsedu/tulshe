"""Bounded actual-main web checks for automatic video framing and one-image editing.

--smoke reads 30-second controls without uploading or submitting anything.
--video-controls uploads one synthetic oriented JPEG and permits one free
reference-copy request, but forbids planning, quotes, preparation and generation.
--image-run uploads one synthetic JPEG, normalizes it automatically and permits
one pinned image quote/job plus one advertised free model preparation.
--video-run uploads that JPEG, plans and approves one30second LTX video.
An uncertain paid admission must be recovered from its original receipt; never
start another run. Raw authenticated receipts stay private under .data.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import stat

ROOT = Path(__file__).resolve().parents[3]
PRIVATE = ROOT / '.data/composer-reference-main-canary'
MODES = {'smoke', 'video-controls', 'video-run', 'image-run'}


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')
    path.chmod(0o600)


def prior_intent(private, mode):
    return any(json.loads(path.read_text()).get('mode') == mode
               and json.loads(path.read_text()).get('mutation_intent')
               for path in private.glob('*/state.json'))


def prior_compiler_fix_case(private, exclude=None):
    return any(path.parent != exclude and json.loads(path.read_text()).get('intent_variant') == 'after-compiler-fix-v1'
               for path in private.glob('*/state.json'))


def compiler_fix_case_allowed(original, proof, original_sha256, compiler_sha256, at=None):
    """One distinct revised request after a proven terminal compiler failure."""
    if (original.get('mode') != 'video-run' or not original.get('plan_id')
            or any(original.get(key) for key in ('job_id', 'quote_id', 'generation_intent'))
            or any(original.get('receipts', {}).get(key) for key in ('job', 'quote'))):
        return False
    bindings = {'schema_version': 'composer-reference-compiler-fix-attestation-v1',
                'original_state_sha256': original_sha256, 'original_plan_id': original['plan_id'],
                'original_chat_id': original.get('chat_id'), 'original_project_id': original.get('project_id'),
                'user_id': 'user_' + original.get('account', ''),
                'workspace_id': 'workspace_beta' if original.get('account') == 'bob' else 'workspace_alpha',
                'original_plan_state': 'blocked', 'original_planning_calls': 5,
                'original_planning_charged_credits': 100, 'original_planning_reserved_credits': 0,
                'original_video_quote_count': 0, 'original_video_job_count': 0,
                'completed_image_state': 'completed', 'completed_image_charged_credits': 20,
                'completed_image_held_credits': 0, 'compiler_source_sha256': compiler_sha256,
                'deployed_compiler_source_sha256': compiler_sha256,
                'failure_code': 'compiler-introduced-camera-cut', 'campaign_credit_cap': 495}
    if any(proof.get(key) != value or value is None for key, value in bindings.items()):
        return False
    if (not re.fullmatch('[a-f0-9]{40}', str(proof.get('compiler_fix_commit', '')))
            or not re.fullmatch('[a-f0-9]{64}', compiler_sha256)
            or not isinstance(proof.get('completed_image_job_id'), str) or not proof['completed_image_job_id']):
        return False
    try:
        observed = datetime.fromisoformat(proof['observed_at'].replace('Z', '+00:00'))
        return observed.tzinfo is not None and 0 <= ((at or datetime.now(timezone.utc)) - observed).total_seconds() <= 1800
    except (KeyError, TypeError, ValueError):
        return False


def observation_allowed(state):
    """Only acknowledged jobs or the original free controls case may resume."""
    if state.get('mode') in {'image-run', 'video-run'}:
        return isinstance(state.get('job_id'), str) and bool(state['job_id'])
    if state.get('mode') != 'video-controls' or not state.get('mutation_intent'):
        return False
    if any(state.get(key) for key in ('job_id', 'quote_id', 'plan_id', 'planning_intent', 'generation_intent')):
        return False
    kinds = {'login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy'}
    counts = state.get('browser_mutations', {})
    return (set(counts) == kinds and all(value == 1 for value in counts.values())
            and all(isinstance(state.get(key), str) and state[key]
                    for key in ('chat_id', 'project_id', 'asset_id', 'copy_id', 'fixture_sha256'))
            and state['asset_id'] != state['copy_id'])


def unsubmitted_resume_allowed(state, attestation, state_sha256, at=None):
    """One original video intent, proven client-aborted before upstream POST."""
    if (state.get('mode') != 'video-run' or state.get('blocked_request') != 'video plan binding differs'
            or not state.get('mutation_intent') or not state.get('planning_intent')
            or any(state.get(key) for key in ('job_id', 'quote_id', 'plan_id', 'generation_intent', 'unsubmitted_resume_intent'))
            or state.get('max_total_credits') != 345 or state.get('generation_retries') != 0
            or state.get('max_video_credits') != 225 or state.get('max_planning_credits') != 120):
        return False
    expected = {'login', 'chat', 'upload', 'part-url', 'part-put', 'complete', 'copy', 'turn', 'plan'}
    counts = state.get('browser_mutations', {})
    if set(counts) != expected or any(value != 1 for value in counts.values()):
        return False
    if any(state.get('receipts', {}).get(key) for key in ('plan', 'quote', 'job')):
        return False
    turn = state.get('receipts', {}).get('turn', {}).get('turn', {})
    bindings = {'schema_version': 'composer-reference-unsubmitted-attestation-v1',
                'state_sha256': state_sha256, 'chat_id': state.get('chat_id'),
                'project_id': state.get('project_id'), 'turn_id': turn.get('id'),
                'user_id': 'user_' + state.get('account', ''),
                'workspace_id': 'workspace_beta' if state.get('account') == 'bob' else 'workspace_alpha',
                'source_asset_id': state.get('asset_id'), 'copy_asset_id': state.get('copy_id'),
                'source_sha256': state.get('fixture_sha256'), 'plan_count': 0, 'job_count': 0, 'quote_count': 0}
    if any(attestation.get(key) != value or value is None for key, value in bindings.items()):
        return False
    if (turn.get('job_id') or turn.get('mode') != 'video' or turn.get('capability_id') != 'video-ltx25'
            or not isinstance(attestation.get('turn_idempotency_key'), str)
            or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', attestation['turn_idempotency_key'])):
        return False
    try:
        observed = datetime.fromisoformat(attestation['observed_at'].replace('Z', '+00:00'))
        current = at or datetime.now(timezone.utc)
        return observed.tzinfo is not None and 0 <= (current - observed).total_seconds() <= 1800
    except (KeyError, TypeError, ValueError):
        return False


def fixture(folder, mode):
    """Original geometric artwork; no human likeness or outside source."""
    from PIL import Image, ImageDraw
    size = (2401, 3199)
    image = Image.new('RGB', size, '#18384d')
    draw = ImageDraw.Draw(image)
    width, height = size
    draw.rectangle((0, 0, width // 3, height // 4), fill='#dc4a28')
    draw.rectangle((width * 2 // 3, height * 3 // 4, width - 1, height - 1), fill='#45dce0')
    draw.ellipse((width // 4, height // 4, width * 3 // 4, height * 3 // 4), fill='#e9bc46')
    path = folder / 'synthetic-oriented-geometric-reference.jpg'
    exif = image.getexif()
    exif[274] = 6
    image.save(path, quality=94, exif=exif)
    path.chmod(0o600)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in MODES:
        mode.add_argument('--' + name, action='store_true')
    mode.add_argument('--observe-only', type=Path)
    mode.add_argument('--resume-unsubmitted', type=Path,
                      help='Resume only the original client-aborted video case, with a fresh private zero-admission SQL attestation.')
    parser.add_argument('--after-compiler-fix', type=Path,
                        help='One distinct revised video request after an attested terminal compiler failure; never resumes the blocked plan.')
    parser.add_argument('--account', choices=('alice', 'bob'), help='Existing funded fixture account; separate accounts allow concurrent video/image checks.')
    for pin in ('image', 'checkpoint', 'adapter', 'release'):
        parser.add_argument('--expected-' + pin)
    args = parser.parse_args()
    os.umask(0o077)
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    observing = args.observe_only is not None
    resuming = args.resume_unsubmitted is not None
    after_fix = args.after_compiler_fix is not None
    if after_fix and (not args.video_run or observing or resuming):
        parser.error('--after-compiler-fix requires a fresh --video-run case.')
    if after_fix:
        original_folder = args.after_compiler_fix.resolve()
        if original_folder.parent != PRIVATE.resolve() or args.after_compiler_fix.is_symlink():
            parser.error('Choose the exact retained original blocked case.')
        compiler_proof_path = original_folder / 'compiler-fix-attestation.json'
        try:
            info = compiler_proof_path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or not 0 < info.st_size <= 65536):
                raise ValueError('A private owned compiler-fix SQL attestation is required')
            compiler_proof = json.loads(compiler_proof_path.read_text())
            original_bytes = (original_folder / 'state.json').read_bytes()
            original_state = json.loads(original_bytes)
            compiler_sha256 = hashlib.sha256((ROOT / 'services/api/video_planning_protocol.py').read_bytes()).hexdigest()
            if not compiler_fix_case_allowed(original_state, compiler_proof, hashlib.sha256(original_bytes).hexdigest(), compiler_sha256):
                raise ValueError('The terminal compiler failure, deployed correction or settled campaign budget is unproven')
            subprocess.run(['git', 'merge-base', '--is-ancestor', compiler_proof['compiler_fix_commit'], 'HEAD'],
                           cwd=ROOT, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            if args.account is not None and args.account != original_state['account']:
                raise ValueError('The revised request must retain the funded original account')
            if prior_compiler_fix_case(PRIVATE):
                raise ValueError('The single compiler-fix revision case already exists; never create another')
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
            parser.error(str(error))
    if observing or resuming:
        requested = args.observe_only if observing else args.resume_unsubmitted
        folder = requested.resolve()
        if folder.parent != PRIVATE.resolve() or requested.is_symlink():
            parser.error('Observe one exact retained campaign folder.')
        state = json.loads((folder / 'state.json').read_text())
        if observing and not observation_allowed(state):
            parser.error('Observe an acknowledged original job or the retained free video-controls upload/copy; never resubmit uncertain admission.')
        if resuming:
            attestation_path = folder / 'unsubmitted-attestation.json'
            try:
                info = attestation_path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o077 or not 0 < info.st_size <= 65536):
                    raise ValueError('A private owned SQL attestation is required')
                attestation = json.loads(attestation_path.read_text())
                state_sha256 = hashlib.sha256((folder / 'state.json').read_bytes()).hexdigest()
                if not unsubmitted_resume_allowed(state, attestation, state_sha256):
                    raise ValueError('The original client abort and fresh zero-admission proof do not match')
            except (OSError, ValueError, TypeError) as error:
                parser.error(str(error))
        selected = state['mode']
        if args.account is not None and args.account != state['account']:
            parser.error('Observation must preserve the original account.')
        for pin in ('image', 'checkpoint', 'adapter', 'release'):
            value = getattr(args, 'expected_' + pin)
            if value is not None and value != state['expected_' + pin]:
                parser.error('Observation must preserve original model pins.')
    else:
        selected = next(name for name in MODES if getattr(args, name.replace('-', '_')))
        if selected in {'image-run', 'video-run'}:
            if not re.fullmatch(r'sha256:[a-f0-9]{64}', args.expected_image or ''):
                parser.error('Supply the exact deployed --expected-image.')
            if any(not re.fullmatch('[a-f0-9]{64}', value or '')
                   for value in (args.expected_checkpoint, args.expected_adapter)):
                parser.error('Supply exact checkpoint and conditioning adapter digests.')
            release = ('flux2-klein-e7b7dc27-d037-reference-v1' if selected == 'image-run'
                       else 'ltx25-formats-49b093a3-v2')
            if args.expected_release != release:
                parser.error('Supply the reviewed native release for this case.')
        if selected != 'smoke' and not after_fix and prior_intent(PRIVATE, selected):
            parser.error('This case already has an original mutation intent. Inspect it; never repeat uploads or generation automatically.')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
        folder = PRIVATE / stamp
        folder.mkdir(mode=0o700)
        state = {'schema_version': 'composer-reference-main-canary-v1', 'mode': selected,
                 'account': args.account or (original_state['account'] if after_fix else 'alice'),
                 'stamp': stamp, 'max_image_credits': 150, 'max_video_credits': 225,
                 'max_planning_credits': 120,
                 'max_total_credits': 150 if selected == 'image-run' else 345 if selected == 'video-run' else 0,
                 'generation_retries': 0, 'no_credit_grants': True,
                 **{'expected_' + pin: getattr(args, 'expected_' + pin) for pin in ('image', 'checkpoint', 'adapter', 'release')}}
        if after_fix:
            state.update(intent_variant='after-compiler-fix-v1', prompt_revision='continuous-shot-timing-beats-v2',
                         prior_blocked_case_state=str(original_folder / 'state.json'), prior_blocked_plan_id=original_state['plan_id'],
                         compiler_fix_commit=compiler_proof['compiler_fix_commit'], compiler_source_sha256=compiler_sha256,
                         compiler_fix_attestation_path=str(compiler_proof_path),
                         compiler_fix_attestation_sha256=hashlib.sha256(compiler_proof_path.read_bytes()).hexdigest(),
                         campaign_credit_cap=495, campaign_previous_charged_credits=120,
                         campaign_maximum_total=465)
        if selected != 'smoke':
            state['input_fixture'] = str(fixture(folder, selected))
        write(folder / 'state.json', state)
    lock = PRIVATE / (selected + '-runner.lock')
    try:
        descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        parser.error('A runner is claimed. Inspect its process and retained intent before any recovery.')
    os.write(descriptor, json.dumps({'pid': os.getpid(), 'folder': str(folder)}).encode())
    os.close(descriptor)
    try:
        if after_fix:
            current_original = (original_folder / 'state.json').read_bytes()
            if (prior_compiler_fix_case(PRIVATE, exclude=folder)
                    or not compiler_fix_case_allowed(json.loads(current_original), compiler_proof,
                                                     hashlib.sha256(current_original).hexdigest(), compiler_sha256)):
                parser.error('The retained failure changed or the one compiler-fix case was already claimed.')
        if not observing and not resuming and not after_fix and selected != 'smoke' and prior_intent(PRIVATE, selected):
            parser.error('An earlier intent exists; never race or repeat an original case.')
        # Keep the original failed/successful report and runner log unchanged.
        # Observation updates the same canonical receipt state through GETs,
        # but writes its diagnostic evidence to a fresh private subdirectory.
        report_folder = folder
        if observing or resuming:
            observation_stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
            report_folder = folder / 'observations' / observation_stamp
            report_folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        if resuming:
            # Recheck under the case lock and preserve the original failed
            # client's state before recording the sole bounded continuation.
            original = (folder / 'state.json').read_bytes()
            if not unsubmitted_resume_allowed(json.loads(original), attestation, hashlib.sha256(original).hexdigest()):
                parser.error('The original case changed before its bounded continuation.')
            (report_folder / 'original-state-before-unsubmitted-resume.json').write_bytes(original)
            state.update(unsubmitted_resume_intent=True, unsubmitted_resume_at=datetime.now(timezone.utc).isoformat(),
                         resume_attestation_sha256=hashlib.sha256(attestation_path.read_bytes()).hexdigest())
            write(folder / 'state.json', state)
        config = report_folder / 'playwright.mjs'
        config.write_text('import {defineConfig} from ' + json.dumps(str(ROOT / 'apps/web/node_modules/@playwright/test/index.mjs'))
                          + ';export default defineConfig(' + json.dumps({
                              'testDir': str(Path(__file__).parent), 'testMatch': 'main_canary.spec.ts',
                              'workers': 1, 'retries': 0, 'timeout': 6600000,
                              'reporter': [['json', {'outputFile': str(report_folder / 'playwright-results.json')}]],
                              'outputDir': str(report_folder / 'playwright-output'),
                              'use': {'trace': 'off', 'screenshot': 'off', 'video': 'off',
                                      'launchOptions': {'args': ['--disable-gpu']}},
                              'projects': [{'name': 'chromium', 'use': {'browserName': 'chromium'}}],
                          }) + ');\n')
        env = {**os.environ, 'TULSHE_COMPOSER_REFERENCE_CANARY': '1',
               'TULSHE_COMPOSER_REFERENCE_STATE': str(folder / 'state.json'),
               'TULSHE_COMPOSER_REFERENCE_OBSERVE': '1' if observing else '0',
               'TULSHE_COMPOSER_REFERENCE_RESUME_UNSUBMITTED': '1' if resuming else '0',
               **({'TULSHE_COMPOSER_REFERENCE_RESUME_ATTESTATION': str(attestation_path)} if resuming else {}),
               'TULSHE_COMPOSER_REFERENCE_REPORT_DIRECTORY': str(report_folder),
               'PLAYWRIGHT_NO_COPY_PROMPT': '1'}
        with (report_folder / 'runner.log').open('w') as log:
            result = subprocess.run([str(ROOT / '.tools/node-v22.23.5-linux-x64/bin/node'),
                                     str(ROOT / 'apps/web/node_modules/@playwright/test/cli.js'),
                                     'test', '--config', str(config)], cwd=ROOT / 'apps/web',
                                    env=env, stdout=log, stderr=subprocess.STDOUT, timeout=6660)
        current = json.loads((folder / 'state.json').read_text())
        print(json.dumps({'passed': result.returncode == 0, 'mode': selected,
                          'state_path': str((folder / 'state.json').relative_to(ROOT)),
                          'report_directory': str(report_folder.relative_to(ROOT)),
                          'job_id': current.get('job_id'), 'browser_passed': current.get('browser_passed', False),
                          'native_30_second_inference_exercised': selected == 'video-run' and current.get('browser_passed', False),
                          'canonical_decode_and_ledger_audit_required': selected in {'image-run', 'video-run'}}))
        raise SystemExit(result.returncode)
    finally:
        lock.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
