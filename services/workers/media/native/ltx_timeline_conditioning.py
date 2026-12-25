"""Bounded per-window positive contexts for the pinned private LTX child.

Import and receipt validation are standard-library only. Heavy pinned modules
are imported only when the private child explicitly opens the native seam.
The original chunk operators still own noise, audio freeze, carry and decode.
Receipts contain hashes/counts only, never text, token IDs or model tensors.
"""
from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import replace
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

SCHEMA = 'ltx-window-conditioning-v1'
FLAG = '--tulshe-window-prompts'
MAX_WINDOWS = 8
MAX_PROMPT_CHARACTERS = 16000
MAX_PROMPT_BYTES = 64000
MAX_TOTAL_PROMPT_BYTES = 100000
MAX_ARGUMENT_BYTES = 100000
TOKENIZER_MAX_LENGTH = 1024
METHOD = 'gemma-sequential-batch1-no-truncation-v1'
APPLICATION = 'video-and-audio-positive-per-native-window'
FIELDS = {'schema_version', 'source_prompt_sha256', 'window_prompts_sha256',
          'negative_prompt_sha256', 'negative_token_count', 'negative_token_ids_sha256',
          'tokenizer_max_length', 'encoding_method', 'prompt_encoder_calls',
          'text_encoder_forward_batches', 'unique_positive_prompts',
          'context_application', 'stage2_audio_frozen', 'completed', 'windows'}
WINDOW_FIELDS = {'index', 'start_frame', 'pixel_frames', 'incoming_carry_frames',
                 'outgoing_carry_frames', 'blend_frames', 'prompt_sha256', 'prompt_tokens',
                 'prompt_token_ids_sha256', 'stage1_context_consumptions', 'stage2_context_consumptions'}
LAYOUT_FIELDS = ('index', 'start_frame', 'pixel_frames', 'incoming_carry_frames',
                 'outgoing_carry_frames', 'blend_frames')
_ACTIVE = False


class TimelineConditioningError(ValueError):
    """Safe code only; private source text never becomes exception content."""


def need(value, code):
    if not value:
        raise TimelineConditioningError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8', 'strict')


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def text_sha(value):
    return hashlib.sha256(value.encode('utf-8', 'strict')).hexdigest()


def _sha(value):
    return type(value) is str and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def _int(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def validate_prompts(prompts):
    need(type(prompts) is list and 1 <= len(prompts) <= MAX_WINDOWS, 'WINDOW_PROMPTS_COUNT')
    total = 0
    for prompt in prompts:
        need(type(prompt) is str and bool(prompt.strip()) and len(prompt) <= MAX_PROMPT_CHARACTERS
             and all((ord(c) >= 32 or c in '\n\r\t') and ord(c) != 127
                     and not 0xD800 <= ord(c) <= 0xDFFF for c in prompt), 'WINDOW_PROMPT_TEXT')
        raw = prompt.encode('utf-8', 'strict')
        need(len(raw) <= MAX_PROMPT_BYTES, 'WINDOW_PROMPT_BYTES')
        total += len(raw)
    need(total <= MAX_TOTAL_PROMPT_BYTES, 'WINDOW_PROMPTS_BYTES')
    return prompts


def prompts_digest(prompts):
    return digest(validate_prompts(prompts))


def parse_argv(argv):
    """Return a copy without one canonical flag; absence preserves all tokens."""
    need(type(argv) is list and all(type(item) is str for item in argv), 'WINDOW_ARGV')
    positions = [i for i, arg in enumerate(argv) if arg == FLAG or arg.startswith(FLAG + '=')]
    if not positions:
        return list(argv), None
    need(len(positions) == 1, 'WINDOW_FLAG_DUPLICATE')
    position = positions[0]
    token = argv[position]
    need(token.startswith(FLAG + '='), 'WINDOW_FLAG_SINGLE_TOKEN')
    raw = token[len(FLAG) + 1:]
    need(0 < len(token.encode('utf-8', 'strict')) <= MAX_ARGUMENT_BYTES, 'WINDOW_FLAG_BYTES')
    try:
        prompts = json.loads(raw)
    except (ValueError, RecursionError):
        raise TimelineConditioningError('WINDOW_FLAG_JSON') from None
    validate_prompts(prompts)
    need(packed(prompts).decode() == raw, 'WINDOW_FLAG_CANONICAL')
    need('--output-path' not in argv or position < argv.index('--output-path'), 'WINDOW_FLAG_PLACEMENT')
    return argv[:position] + argv[position + 1:], prompts


def _layout(rows):
    need(type(rows) is list and 1 <= len(rows) <= MAX_WINDOWS, 'WINDOW_LAYOUT_COUNT')
    for i, row in enumerate(rows):
        need(type(row) is dict and set(row) == set(LAYOUT_FIELDS)
             and all(type(row[k]) is int for k in LAYOUT_FIELDS) and row['index'] == i
             and 0 <= row['start_frame'] < 721 and 1 <= row['pixel_frames'] <= 121
             and (row['pixel_frames'] - 1) % 8 == 0
             and row['incoming_carry_frames'] == (0 if i == 0 else 25)
             and row['outgoing_carry_frames'] == (0 if i == len(rows) - 1 else 25)
             and row['blend_frames'] == row['outgoing_carry_frames'], 'WINDOW_LAYOUT')
        need(i == len(rows) - 1 or row['pixel_frames'] == 121, 'WINDOW_LAYOUT_FULL_WINDOW')
        need(row['pixel_frames'] > row['incoming_carry_frames'] and
             (i != 0 or row['start_frame'] == 0), 'WINDOW_LAYOUT_START')
        if i:
            prior = rows[i - 1]
            need(row['start_frame'] == prior['start_frame'] + prior['pixel_frames'] - 25,
                 'WINDOW_LAYOUT_CONTINUITY')
    need(rows[-1]['start_frame'] + rows[-1]['pixel_frames'] <= 721, 'WINDOW_LAYOUT_END')
    return rows


def validate_receipt(value, *, prompts=None, windows=None):
    """Closed scalar receipt; optionally bind the exact accepted array/layout."""
    need(type(value) is dict and set(value) == FIELDS and value['schema_version'] == SCHEMA,
         'WINDOW_RECEIPT_SCHEMA')
    need(all(_sha(value[k]) for k in ('source_prompt_sha256', 'window_prompts_sha256',
             'negative_prompt_sha256', 'negative_token_ids_sha256')), 'WINDOW_RECEIPT_HASH')
    need(type(value['tokenizer_max_length']) is int and value['tokenizer_max_length'] == TOKENIZER_MAX_LENGTH
         and value['encoding_method'] == METHOD and value['context_application'] == APPLICATION
         and type(value['prompt_encoder_calls']) is int and value['prompt_encoder_calls'] == 1
         and value['stage2_audio_frozen'] is True and value['completed'] is True,
         'WINDOW_RECEIPT_METHOD')
    rows = value['windows']
    need(type(rows) is list and 1 <= len(rows) <= MAX_WINDOWS
         and all(type(row) is dict and set(row) == WINDOW_FIELDS for row in rows), 'WINDOW_RECEIPT_WINDOWS')
    layout = _layout([{key: row[key] for key in LAYOUT_FIELDS} for row in rows])
    need(_int(value['negative_token_count'], 1, TOKENIZER_MAX_LENGTH)
         and _int(value['unique_positive_prompts'], 1, len(rows))
         and type(value['text_encoder_forward_batches']) is int
         and value['text_encoder_forward_batches'] == value['unique_positive_prompts'] + 1,
         'WINDOW_RECEIPT_ENCODING')
    for row in rows:
        need(_sha(row['prompt_sha256']) and _sha(row['prompt_token_ids_sha256'])
             and _int(row['prompt_tokens'], 1, TOKENIZER_MAX_LENGTH)
             and type(row['stage1_context_consumptions']) is int and row['stage1_context_consumptions'] == 1
             and type(row['stage2_context_consumptions']) is int and row['stage2_context_consumptions'] == 1,
             'WINDOW_RECEIPT_CONSUMPTION')
    need(len({row['prompt_sha256'] for row in rows}) == value['unique_positive_prompts'], 'WINDOW_RECEIPT_UNIQUE')
    seen = {}
    for row in rows:
        token_record = (row['prompt_tokens'], row['prompt_token_ids_sha256'])
        need(row['prompt_sha256'] not in seen or seen[row['prompt_sha256']] == token_record,
             'WINDOW_RECEIPT_REPEAT_TOKEN_DRIFT')
        seen[row['prompt_sha256']] = token_record
    if prompts is not None:
        validate_prompts(prompts)
        need(len(prompts) == len(rows) and value['window_prompts_sha256'] == prompts_digest(prompts)
             and all(row['prompt_sha256'] == text_sha(prompt) for row, prompt in zip(rows, prompts)),
             'WINDOW_RECEIPT_PROMPTS')
    if windows is not None:
        need(layout == _layout(windows), 'WINDOW_RECEIPT_LAYOUT')
    return value


def _argument(argv, flag):
    need(argv.count(flag) == 1, 'WINDOW_NATIVE_ARGUMENT')
    index = argv.index(flag) + 1
    need(index < len(argv), 'WINDOW_NATIVE_ARGUMENT')
    return argv[index]


def _scalar(value):
    if type(value) is not int:
        value = value.item()
    need(type(value) is int and value >= 0, 'WINDOW_TOKEN_VALUE')
    return value


def _native_layout(chunk):
    row = chunk.layout
    return {'start_frame': row.start_pixel_frame, 'pixel_frames': row.pixel_frames,
            'incoming_carry_frames': row.prev_video_carry_frames,
            'outgoing_carry_frames': row.next_video_carry_frames, 'blend_frames': row.next_video_blend_frames}


def _write_receipt(output, receipt):
    """Publish last without replacing any previous/unknown sidecar."""
    directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = '.' + output.name + '.timeline-' + secrets.token_hex(12)
    final = output.name + '.timeline-conditioning.json'
    try:
        parent = os.fstat(directory)
        need(parent.st_uid == os.getuid() and not stat.S_IMODE(parent.st_mode) & 0o077,
             'WINDOW_OUTPUT_CUSTODY')
        source = os.stat(output.name, dir_fd=directory, follow_symlinks=False)
        need(stat.S_ISREG(source.st_mode) and source.st_uid == os.getuid(), 'WINDOW_OUTPUT_MISSING')
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(packed(receipt) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, final, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass
        os.close(directory)


class WindowConditioning(AbstractContextManager):
    """One private ti2vid run; injected seams permit CPU-only integration tests."""
    def __init__(self, prompts, *, argv, seams=None, windows=None):
        self.prompts = list(validate_prompts(prompts))
        self.argv = list(argv)
        need('--refine-audio' not in argv and '--enhance-prompt' not in argv,
             'WINDOW_UNSUPPORTED_ENHANCEMENT')
        need(_argument(argv, '--frame-rate') == '24' and _argument(argv, '--chunk-pixel-frames') == '121'
             and _argument(argv, '--chunk-carry-frames') == _argument(argv, '--chunk-blend-frames') == '25',
             'WINDOW_NATIVE_LAYOUT')
        frames = _argument(argv, '--num-frames')
        need(re.fullmatch(r'[0-9]{1,3}', frames) and 25 <= int(frames) <= 721 and (int(frames) - 1) % 24 == 0,
             'WINDOW_NATIVE_FRAMES')
        if windows is None:
            from .story_ltx_binding import chunk_layout
            windows = chunk_layout((int(frames) - 1) // 24)
        self.windows = _layout(windows)
        need(len(self.prompts) == len(self.windows)
             and self.windows[-1]['start_frame'] + self.windows[-1]['pixel_frames'] == int(frames),
             'WINDOW_PROMPT_LAYOUT_COUNT')
        self.output = Path(_argument(argv, '--output-path'))
        need(self.output.is_absolute() and self.output.resolve() == self.output
             and not os.path.lexists(str(self.output) + '.timeline-conditioning.json'), 'WINDOW_OUTPUT_PATH')
        self.seams = seams
        self.patches = []
        self.calls = 0
        self.forwards = 0
        self.planners = 0
        self.operators = 0
        self.contexts = {}
        self.token_records = []
        self.stage_rows = {1: [], 2: []}
        self.encoding = None
        self.token_events = []

    def _patch(self, owner, name, value):
        self.patches.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)

    def __enter__(self):
        global _ACTIVE
        need(not _ACTIVE, 'WINDOW_HOOK_ALREADY_ACTIVE')
        _ACTIVE = True
        try:
            if self.seams is None:
                from types import SimpleNamespace
                self.seams = SimpleNamespace(
                    prompt_encoder_class=importlib.import_module('ltx_pipelines.utils.blocks').PromptEncoder,
                    text_encoder_class=importlib.import_module('ltx_core.text_encoders.gemma.encoders.base_encoder').LTXGemmaTextEncoder,
                    tokenizer_class=importlib.import_module('ltx_core.text_encoders.gemma.tokenizer').LTXGemmaTokenizer,
                    chunks=importlib.import_module('ltx_pipelines.chunks'))
            self._install()
            return self
        except BaseException:
            self._restore()
            raise

    def _restore(self):
        global _ACTIVE
        for owner, name, original in reversed(self.patches):
            setattr(owner, name, original)
        self.patches.clear()
        self.contexts.clear()  # Release cached device encodings before story's final CUDA drain.
        _ACTIVE = False

    def _install(self):
        seams = self.seams
        original_tokens = seams.tokenizer_class.tokenize_with_weights
        original_encode = seams.text_encoder_class.encode
        original_prompts = seams.prompt_encoder_class.__call__
        original_plan = seams.chunks.generate_uniform_chunks
        original_denoise = seams.chunks.denoise_chunks
        owner = self

        def tokenize(tokenizer, text, return_word_ids=False):
            need(owner.encoding == text and return_word_ids is False, 'WINDOW_UNEXPECTED_TOKENIZATION')
            need(type(tokenizer.max_length) is int and tokenizer.max_length == TOKENIZER_MAX_LENGTH,
                 'WINDOW_TOKENIZER_LENGTH')
            normalized = text.strip()
            encoded = tokenizer.tokenizer(normalized, padding=False, truncation=False, return_tensors=None)
            ids = encoded['input_ids']
            need(type(ids) is list and all(type(item) is int and item >= 0 for item in ids), 'WINDOW_RAW_TOKEN_IDS')
            bos = tokenizer.tokenizer.bos_token_id
            need(type(bos) is int and bos >= 0, 'WINDOW_TOKENIZER_BOS')
            if not ids or ids[0] != bos:
                ids = [bos, *ids]
            need(1 <= len(ids) <= tokenizer.max_length, 'WINDOW_PROMPT_WOULD_TRUNCATE')
            value = original_tokens(tokenizer, text, return_word_ids=False)
            need(type(value) is dict and set(value) == {'gemma'} and len(value['gemma']) == tokenizer.max_length,
                 'WINDOW_CONSUMED_TOKEN_SHAPE')
            pairs = [(_scalar(token), _scalar(weight)) for token, weight in value['gemma']]
            need(all(weight in (0, 1) for _, weight in pairs)
                 and [token for token, weight in pairs if weight] == ids, 'WINDOW_CONSUMED_TOKENS_CHANGED')
            owner.token_events.append({'prompt_sha256': text_sha(text), 'count': len(ids), 'token_ids_sha256': digest(ids)})
            return value

        def encode(encoder, prompts):
            need(owner.encoding is None and type(prompts) is list and prompts == owner.encode_order,
                 'WINDOW_UNEXPECTED_ENCODER_CALL')
            result = []
            for text in prompts:
                owner.encoding = text
                owner.token_events = []
                try:
                    outputs = original_encode(encoder, [text])
                finally:
                    owner.encoding = None
                need(type(outputs) is list and len(outputs) == 1 and len(owner.token_events) == 1,
                     'WINDOW_ENCODER_RESULT')
                result.extend(outputs)
                owner.token_records.append(owner.token_events[0])
                owner.forwards += 1
            return result

        def prompt_encoder(encoder, prompts, **kwargs):
            need(owner.calls == 0 and type(prompts) is list and len(prompts) == 2
                 and all(type(text) is str for text in prompts) and not kwargs.get('enhance_first_prompt', False),
                 'WINDOW_PROMPT_ENCODER_SCOPE')
            owner.calls += 1
            owner.source_prompt = prompts[0]
            owner.negative_prompt = prompts[1]
            unique = list(dict.fromkeys(owner.prompts))
            owner.encode_order = [*unique, prompts[1]]
            outputs = original_prompts(encoder, owner.encode_order, **kwargs)
            need(type(outputs) is list and len(outputs) == len(owner.encode_order)
                 and owner.forwards == len(owner.encode_order), 'WINDOW_PROCESSED_CONTEXTS')
            for text, context in zip(unique, outputs):
                need(context.video_encoding is not None and context.audio_encoding is not None,
                     'WINDOW_MISSING_MODALITY_CONTEXT')
                owner.contexts[text] = context
            return [owner.contexts[owner.prompts[0]], outputs[-1]]

        def planner(*args, **kwargs):
            need(owner.calls == 1 and owner.planners == 0, 'WINDOW_NATIVE_PLANNER_SCOPE')
            owner.planners += 1
            need(kwargs['target'].frames == owner.windows[-1]['start_frame'] + owner.windows[-1]['pixel_frames'],
                 'WINDOW_TARGET_FRAMES')
            chunks = original_plan(*args, **kwargs)
            def selected():
                count = 0
                for count, chunk in enumerate(chunks, 1):
                    index = count - 1
                    need(index < len(owner.windows) and _native_layout(chunk) ==
                         {key: owner.windows[index][key] for key in LAYOUT_FIELDS if key != 'index'},
                         'WINDOW_ACTUAL_PLANNER_LAYOUT')
                    context = owner.contexts[owner.prompts[index]]
                    yield replace(chunk, video_context=context.video_encoding, audio_context=context.audio_encoding)
                need(count == len(owner.windows), 'WINDOW_ACTUAL_PLANNER_COUNT')
            return selected()

        def denoise(chunks, stage, *args, **kwargs):
            owner.operators += 1
            number = owner.operators
            need(number in (1, 2) and kwargs.get('freeze_audio', False) is (number == 2), 'WINDOW_STAGE_POLICY')
            current = []
            def selected():
                count = 0
                for count, chunk in enumerate(chunks, 1):
                    index = count - 1
                    need(index < len(owner.windows) and _native_layout(chunk) ==
                         {key: owner.windows[index][key] for key in LAYOUT_FIELDS if key != 'index'},
                         'WINDOW_STAGE_LAYOUT')
                    context = owner.contexts[owner.prompts[index]]
                    need(chunk.video_context is context.video_encoding and chunk.audio_context is context.audio_encoding,
                         'WINDOW_STAGE_CONTEXT_CHANGED')
                    current[:] = [index, context, False]
                    yield chunk
                    need(current[2] is True, 'WINDOW_STAGE_NOT_CONSUMED')
                need(count == len(owner.windows), 'WINDOW_STAGE_COUNT')
            class Stage:
                def __getattr__(self, name):
                    return getattr(stage, name)
                def __call__(self, *stage_args, **stage_kwargs):
                    need(len(current) == 3 and current[2] is False, 'WINDOW_STAGE_REPEATED')
                    modalities = stage_kwargs['modalities']
                    context = current[1]
                    need(modalities.video is not None and modalities.audio is not None
                         and modalities.video.context is context.video_encoding
                         and modalities.audio.context is context.audio_encoding,
                         'WINDOW_STAGE_MODALITY_CONTEXT')
                    result = stage(*stage_args, **stage_kwargs)
                    current[2] = True
                    owner.stage_rows[number].append(current[0])
                    return result
            return original_denoise(selected(), Stage(), *args, **kwargs)

        self._patch(seams.tokenizer_class, 'tokenize_with_weights', tokenize)
        self._patch(seams.text_encoder_class, 'encode', encode)
        self._patch(seams.prompt_encoder_class, '__call__', prompt_encoder)
        self._patch(seams.chunks, 'generate_uniform_chunks', planner)
        self._patch(seams.chunks, 'denoise_chunks', denoise)

    def receipt(self):
        need(self.calls == self.planners == 1 and self.operators == 2
             and all(self.stage_rows[stage] == list(range(len(self.windows))) for stage in (1, 2))
             and len(self.token_records) == len(self.encode_order) == self.forwards, 'WINDOW_INCOMPLETE')
        unique = list(dict.fromkeys(self.prompts))
        token_by_prompt = dict(zip(unique, self.token_records))
        negative = self.token_records[-1]
        rows = []
        for layout, prompt in zip(self.windows, self.prompts):
            tokens = token_by_prompt[prompt]
            rows.append({**layout, 'prompt_sha256': text_sha(prompt), 'prompt_tokens': tokens['count'],
                         'prompt_token_ids_sha256': tokens['token_ids_sha256'],
                         'stage1_context_consumptions': 1, 'stage2_context_consumptions': 1})
        value = {'schema_version': SCHEMA, 'source_prompt_sha256': text_sha(self.source_prompt),
                 'window_prompts_sha256': prompts_digest(self.prompts),
                 'negative_prompt_sha256': text_sha(self.negative_prompt),
                 'negative_token_count': negative['count'], 'negative_token_ids_sha256': negative['token_ids_sha256'],
                 'tokenizer_max_length': TOKENIZER_MAX_LENGTH, 'encoding_method': METHOD,
                 'prompt_encoder_calls': self.calls, 'text_encoder_forward_batches': self.forwards,
                 'unique_positive_prompts': len(unique), 'context_application': APPLICATION,
                 'stage2_audio_frozen': True, 'completed': True, 'windows': rows}
        return validate_receipt(value, prompts=self.prompts, windows=self.windows)

    def __exit__(self, kind, error, traceback):
        try:
            if kind is None:
                _write_receipt(self.output, self.receipt())
        finally:
            self._restore()
        return False


def condition_windows(prompts, *, argv, seams=None, windows=None):
    return WindowConditioning(prompts, argv=argv, seams=seams, windows=windows)
