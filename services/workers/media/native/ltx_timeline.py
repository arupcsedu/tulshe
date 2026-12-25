"""Pure, source-preserving timed prompts for the pinned LTX temporal layout.

This parses user-authored instructions; it does not infer events, identities,
approval, rendered fidelity, or quality. Ranges are half-open frame intervals.
An absent timeline preserves the historical single-prompt native contract.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

SCHEMA = 'ltx-timeline-v1'
FPS, WINDOW_FRAMES, CARRY_FRAMES = 24, 121, 25
MAX_PROMPT_CHARACTERS, MAX_BEATS = 16000, 64
FLAG = '--tulshe-window-prompts='
MAX_WINDOW_ARGUMENT_BYTES = 100000
_TIME = r'(?:\d{1,3}:\d{2}(?:\.\d{1,3})?|\d{1,3}(?:\.\d{1,3})?)'
_HEADER = re.compile(
    r'^\s*(?:(?:scene|shot|beat)\s*\d*\s*:\s*)?'
    r'(?P<bracket>\[)?\s*(?:from\s+)?(?P<start>'+_TIME+r')(?P<start_unit>\s*(?:seconds?|secs?|s)\b)?'
    r'\s*(?:[-\u2013\u2014]|\bto\b)\s*(?P<end>'+_TIME+r')(?P<end_unit>\s*(?:seconds?|secs?|s)\b)?'
    r'\s*(?P<close>\])?\s*(?P<separator>[:\u2013\u2014-]\s*)?(?P<text>.*)$', re.IGNORECASE)
_MALFORMED_HEADER = re.compile(r'^\s*(?:(?:scene|shot|beat)\s*\d*\s*:\s*)?'
    r'(?:\[\s*\d[^\]\n]*[-\u2013\u2014]|\d+:\d[^\n]*[-\u2013\u2014])', re.IGNORECASE)
_MARKDOWN_ITEM = re.compile(r'^\s*(?:[-*+]\s+|\d+[.)]\s+)')
_UNSUPPORTED_MARKDOWN_TIME = re.compile(r'^\s*(?:(?:[-*+>#]+|\d+[.)])\s*)+'
    r'(?:\[\s*\d[^\n]*(?:[-\u2013\u2014]|\bto\b)|'
    r'\d{1,3}:\d[^\n]*(?:[-\u2013\u2014]|\bto\b)|'
    +_TIME+r'\s*(?:seconds?|secs?|s)?\s*(?:[-\u2013\u2014]|\bto\b)\s*'+_TIME+
    r'\s*(?:seconds?\b|secs?\b|s\b|:))', re.IGNORECASE)
_MODIFIERS = r'(?:(?:continuous|epic|cinematic|documentary|tracking|single|unbroken|wide|close-up|long|photorealistic|realistic|animated|action|camera|high-quality|slow|aerial|establishing)\s+){0,8}'
_DURATION = [
    re.compile(r'\b(?:(?:total|overall|video|clip)\s+)?duration\s*(?:is\s*)?[:=]?\s*'
               r'(?P<n>\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s)\b', re.IGNORECASE),
    re.compile(r'\b(?P<n>\d+(?:\.\d+)?)\s*[- ]?\s*(?:seconds?|secs?|s)\s+'+_MODIFIERS+r'(?:video|clip|film|animation|shot|take)\b', re.IGNORECASE),
    re.compile(r'\b(?:video|clip|film|animation)\s+(?:lasting|of)\s+(?P<n>\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s)\b', re.IGNORECASE),
]
_OVERALL_DURATION = re.compile(r'\b(?:total|overall)\s+duration\s*(?:is\s*)?[:=]?\s*'
    r'(?P<n>\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s)\b', re.IGNORECASE)
_HOLD = re.compile(r'^\s*(?:hold|continue\s+the\s+(?:current|previous)\s+(?:shot|scene|action))\b', re.IGNORECASE)


class TimelineError(ValueError):
    def __init__(self, code, message, **details):
        self.code, self.message, self.details = code, message, details
        super().__init__(code+': '+message)


def _error(code, message, **details):
    raise TimelineError(code, message, **details)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def _frame(value):
    try:
        if ':' in value:
            minutes, seconds = value.split(':')
            if Decimal(seconds) >= 60:
                _error('TIMELINE_TIMESTAMP', 'Timestamp seconds must be below 60.')
            seconds = Decimal(minutes)*60+Decimal(seconds)
        else:
            seconds = Decimal(value)
        frames = seconds*FPS
    except (InvalidOperation, ValueError):
        _error('TIMELINE_TIMESTAMP', 'Use seconds or minute:second timestamps.')
    if frames != frames.to_integral_value():
        _error('TIMELINE_TIME_GRID', 'Each timestamp must align with the 24 fps frame grid.', timestamp=value)
    return int(frames)


def native_windows(duration_seconds):
    """The actual 121/25 causal-grid layout; final native padding is not an action."""
    if type(duration_seconds) is not int or not 1 <= duration_seconds <= 30:
        _error('TIMELINE_DURATION', 'Select an integer duration from 1 to 30 seconds.')
    target = FPS*duration_seconds+1
    target_latents, window_latents, carry_latents = (target-1)//8+1, 16, 4
    if target_latents <= window_latents:
        sizes = [target]
    else:
        full, remainder = divmod(target_latents-window_latents, window_latents-carry_latents)
        sizes = [WINDOW_FRAMES]*(1+full)
        if remainder:
            sizes.append((carry_latents+remainder-1)*8+1)
    end, result = 0, []
    for index, size in enumerate(sizes):
        carry = CARRY_FRAMES if index else 0
        start = end-carry
        result.append({'index':index, 'start_frame':start, 'pixel_frames':size,
                       'carry_end_frame':start+carry, 'end_frame':min(start+size, FPS*duration_seconds)})
        end += size-carry
    if end != target:
        _error('TIMELINE_LAYOUT', 'Native temporal windows do not cover the requested duration.')
    return result


def _seconds(frame):
    # Decimal division can repeat for a frame; retain an exact frame label too.
    return format(Decimal(frame)/FPS, '.3f').rstrip('0').rstrip('.') or '0'


def _section(beats, start, end):
    result = []
    for beat in beats:
        lo, hi = max(start, beat['start_frame']), min(end, beat['end_frame'])
        if lo < hi:
            result.append(f"- {beat['id']} [{_seconds(lo)}–{_seconds(hi)}s; frames {lo}:{hi}]: {beat['text']}")
    return '\n'.join(result)


def _compile_windows(global_description, beats, duration_seconds):
    windows = native_windows(duration_seconds)
    prompts = []
    for w in windows:
        parts = [f"Timeline window {w['index']+1}/{len(windows)}. Absolute clip time {_seconds(w['start_frame'])}–{_seconds(w['end_frame'])} seconds."]
        if global_description:
            parts.append('Global description (applies throughout):\n'+global_description)
        if w['carry_end_frame'] > w['start_frame']:
            parts.append('Inherited overlap; continue this existing state, do not restart or repeat its action:\n'+
                         _section(beats, w['start_frame'], w['carry_end_frame']))
        parts.append('Upcoming action in this window; perform in the stated absolute order:\n'+
                     _section(beats, w['carry_end_frame'], w['end_frame']))
        prompts.append('\n\n'.join(parts))
    return prompts


def compile_timeline(prompt, duration_seconds):
    """Return an exact canonical timed plan, or None for an untimed prompt.

    Global notes precede the first header. Every subsequent line belongs to its
    beat unchanged. A gap requires an explicit, timestamped Hold beat; this
    parser never invents a missing action or extends a beat silently.
    """
    if type(prompt) is not str or not prompt.strip() or len(prompt)>MAX_PROMPT_CHARACTERS or '\x00' in prompt:
        _error('TIMELINE_PROMPT', 'Supply a bounded nonempty UTF-8 prompt.')
    try:
        prompt.encode('utf-8', errors='strict')
    except UnicodeError:
        _error('TIMELINE_PROMPT', 'Supply a valid UTF-8 prompt.')
    native_windows(duration_seconds)
    notes, raw, active = [], [], None
    for line in prompt.splitlines():
        # Strip a single Markdown list delimiter only for header recognition.
        # Non-header source lines retain their original list/spacing verbatim.
        header_line = _MARKDOWN_ITEM.sub('',line,count=1)
        match = _HEADER.fullmatch(header_line)
        if match and not (match['bracket'] or ':'in match['start'] or ':'in match['end']
                          or match['start_unit'] or match['end_unit'] or match['separator']):
            match = None  # e.g. "3–5 red cubes" is a count, not a timed header.
        if match:
            if bool(match['bracket']) != bool(match['close']):
                _error('TIMELINE_HEADER', 'Close each timestamp header with its matching bracket.')
            active = {'start_frame':_frame(match['start']), 'end_frame':_frame(match['end']), 'lines':[match['text']]}
            raw.append(active)
        elif _MALFORMED_HEADER.match(header_line) or _UNSUPPORTED_MARKDOWN_TIME.match(header_line):
            _error('TIMELINE_HEADER', 'Use [minute:second–minute:second] or an explicit seconds range for each timeline header.')
        elif active is None:
            notes.append(line)
        else:
            active['lines'].append(line)
    # Production-length prose belongs to the global description. A timed beat
    # may itself describe a five-second shot without changing the whole clip.
    global_description = '\n'.join(notes).strip('\n')
    declared = {Decimal(match['n']) for pattern in _DURATION for match in pattern.finditer(global_description)}
    declared.update(Decimal(match['n'])for match in _OVERALL_DURATION.finditer(prompt))
    if declared and declared != {Decimal(duration_seconds)}:
        _error('TIMELINE_DURATION_MISMATCH', 'The prompt duration conflicts with the selected duration. Edit the prompt or select the matching duration.',
               selected_duration_seconds=duration_seconds, declared_duration_seconds=sorted(str(n) for n in declared))
    if not raw:
        return None
    if len(raw)>MAX_BEATS:
        _error('TIMELINE_BEAT_LIMIT', 'Use at most 64 explicit timeline beats.')
    expected_end, beats = 0, []
    for index, item in enumerate(raw):
        start, end = item['start_frame'], item['end_frame']
        if end <= start:
            _error('TIMELINE_RANGE', 'Every timeline beat needs an end after its start.', beat=index+1)
        if end > FPS*duration_seconds:
            _error('TIMELINE_OUT_OF_RANGE', 'A timeline range exceeds the selected duration. Edit the range or select a longer duration.',
                   beat=index+1, end_frame=end, selected_duration_seconds=duration_seconds)
        if start != expected_end:
            _error('TIMELINE_GAP' if start>expected_end else 'TIMELINE_OVERLAP',
                   'Timeline beats must be ordered and contiguous. Add an explicit Hold beat for any intended pause.',
                   beat=index+1, expected_start_frame=expected_end, actual_start_frame=start)
        text = '\n'.join(item['lines']).strip('\n')
        if not text.strip():
            _error('TIMELINE_EMPTY_BEAT', 'Describe each beat, or write Hold with the state to preserve.', beat=index+1)
        beats.append({'id':f'beat-{index+1:03d}', 'start_frame':start, 'end_frame':end,
                      'text':text, 'hold':bool(_HOLD.match(text))})
        expected_end = end
    if expected_end != FPS*duration_seconds:
        _error('TIMELINE_INCOMPLETE', 'The final beat must end at the selected duration. Add an explicit Hold beat to cover a remaining interval.',
               final_end_frame=expected_end, expected_end_frame=FPS*duration_seconds)
    plan = {'schema_version':SCHEMA, 'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
            'duration_seconds':duration_seconds, 'frame_rate':FPS, 'global_description':global_description,
            'beats':beats, 'window_prompts':_compile_windows(global_description, beats, duration_seconds)}
    window_prompt_argument(plan)  # Reject an unexecutable argv before admission.
    return plan


def validate_timeline(plan, prompt, duration_seconds):
    expected = compile_timeline(prompt, duration_seconds)
    if type(plan) is not dict or expected is None or plan != expected:
        _error('TIMELINE_BINDING', 'The frozen timeline differs from its original prompt and duration.')
    return deepcopy(expected)


def validate_plan(plan):
    """Validate a transported plan structurally; source authority also recomputes it."""
    fields = {'schema_version','prompt_sha256','duration_seconds','frame_rate','global_description','beats','window_prompts'}
    if type(plan) is not dict or set(plan) != fields or plan.get('schema_version') != SCHEMA:
        _error('TIMELINE_SCHEMA', 'Use a canonical LTX timeline.')
    beats = plan.get('beats')
    if (type(beats) is not list or not 1 <= len(beats) <= MAX_BEATS
            or type(plan.get('global_description')) is not str
            or type(plan.get('prompt_sha256')) is not str
            or not re.fullmatch('[a-f0-9]{64}', plan['prompt_sha256'])
            or type(plan.get('frame_rate')) is not int or plan['frame_rate'] != FPS):
        _error('TIMELINE_SCHEMA', 'Use a canonical LTX timeline.')
    native_windows(plan.get('duration_seconds'))
    end = 0
    for index, beat in enumerate(beats):
        if (type(beat) is not dict or set(beat) != {'id','start_frame','end_frame','text','hold'}
                or beat['id'] != f'beat-{index+1:03d}' or type(beat['start_frame']) is not int
                or type(beat['end_frame']) is not int or beat['start_frame'] != end
                or not beat['start_frame'] < beat['end_frame'] <= FPS*plan['duration_seconds']
                or type(beat['text']) is not str or not beat['text'].strip()
                or type(beat['hold']) is not bool or beat['hold'] != bool(_HOLD.match(beat['text']))):
            _error('TIMELINE_SCHEMA', 'Use ordered, contiguous canonical timeline beats.')
        end = beat['end_frame']
    texts = [plan['global_description'], *(beat['text'] for beat in beats)]
    if sum(map(len, texts)) > MAX_PROMPT_CHARACTERS or any('\x00' in text for text in texts):
        _error('TIMELINE_SCHEMA', 'Timeline descriptions exceed their bounded source.')
    try:
        for text in texts:text.encode('utf-8', errors='strict')
    except UnicodeError:
        _error('TIMELINE_SCHEMA', 'Use valid UTF-8 timeline descriptions.')
    if end != FPS*plan['duration_seconds']:
        _error('TIMELINE_INCOMPLETE', 'The timeline must cover the full selected duration.')
    expected = _compile_windows(plan['global_description'], beats, plan.get('duration_seconds'))
    if plan.get('window_prompts') != expected:
        _error('TIMELINE_BINDING', 'Window prompts differ from the frozen timeline.')
    return deepcopy(plan)


def window_prompts(plan):
    return validate_plan(plan)['window_prompts']


def timeline_digest(plan):
    window_prompts(plan)
    return hashlib.sha256(_json(plan).encode()).hexdigest()


def window_prompt_argument(plan):
    argument = FLAG+_json(window_prompts(plan))
    if len(argument.encode('utf-8')) > MAX_WINDOW_ARGUMENT_BYTES:
        _error('TIMELINE_ARGUMENT_LIMIT', 'The timed instructions exceed the native argument limit. Shorten shared notes or beat descriptions.',
               max_argument_bytes=MAX_WINDOW_ARGUMENT_BYTES)
    return argument


def window_prompts_digest(plan):
    return hashlib.sha256(_json(window_prompts(plan)).encode()).hexdigest()


digest = timeline_digest
