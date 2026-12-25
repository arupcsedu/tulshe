"""Pure source/timing controls; these do not qualify generated video fidelity."""
from copy import deepcopy
import hashlib
import json

import pytest

from . import ltx_timeline as timeline


def script(duration=30):
    return ('Original red cube and blue sphere; preserve their appearance.\n'
            '[0:00–0:05] The red cube enters from the left.\n'
            '  Keep the camera level.\n'
            '[0:05–0:10] The blue sphere crosses behind it.\n'
            f'[0:10–0:{duration:02d}] Hold the final two-character composition.')


@pytest.mark.parametrize('text',[
    'A red cube moves left.', '3–5 red cubes move gently.',
    '# 3–5 red cubes move gently.', '- - 3–5 red cubes move gently.',
    'A camera moves for 30 seconds before turning.',
    'Scene 1: a cube.\nScene 2: a sphere.',
])
def test_untimed_descriptions_and_count_ranges_keep_historical_prompt_contract(text):
    assert timeline.compile_timeline(text,25) is None


@pytest.mark.parametrize('line',[
    'Duration: 30 seconds', 'Overall duration is 30s', 'A 30-second video',
    'A continuous, epic 30-second cinematic documentary tracking shot of a mountain.',
    'A 30 second unbroken take', 'A video lasting 30 seconds',
])
def test_explicit_whole_production_duration_conflict_is_not_silently_trimmed(line):
    prompt=line+'\n[0:00–0:25] Hold the final composition.'
    with pytest.raises(timeline.TimelineError,match='TIMELINE_DURATION_MISMATCH') as exc:
        timeline.compile_timeline(prompt,25)
    assert exc.value.details['selected_duration_seconds']==25
    assert exc.value.details['declared_duration_seconds']==['30']


@pytest.mark.parametrize('headers',[
    '[0:00–0:05] First.\n[0:05–0:20] Hold state.',
    '0:00 - 0:05: First.\n0:05 - 0:20: Hold state.',
    '0–5s: First.\n5–20s: Hold state.',
    '0 to 5 seconds: First.\n5 to 20 seconds: Hold state.',
    '0-5: First.\n5-20: Hold state.',
    'Shot 1: [0:00–0:05] First.\nShot 2: [0:05–0:20] Hold state.',
    '- [0:00–0:05] First.\n- [0:05–0:20] Hold state.',
    '1. [0:00–0:05] First.\n2. [0:05–0:20] Hold state.',
    '* [0:00–0:05] First.\n* [0:05–0:20] Hold state.',
    '1) [0:00–0:05] First.\n2) [0:05–0:20] Hold state.',
])
def test_explicit_timestamp_and_plain_seconds_headers_share_exact_frame_intervals(headers):
    plan=timeline.compile_timeline(headers,20)
    assert [(b['start_frame'],b['end_frame'])for b in plan['beats']]==[(0,120),(120,480)]
    assert plan['beats'][0]['text']=='First.' and plan['beats'][1]['hold']is True


def test_preserves_user_beats_unicode_internal_spacing_and_source_binding():
    prompt=script()
    plan=timeline.compile_timeline(prompt,30)
    assert plan['prompt_sha256']==hashlib.sha256(prompt.encode()).hexdigest()
    assert plan['global_description']=='Original red cube and blue sphere; preserve their appearance.'
    assert plan['beats'][0]['text']=='The red cube enters from the left.\n  Keep the camera level.'
    assert [b['id']for b in plan['beats']]==['beat-001','beat-002','beat-003']
    assert timeline.validate_timeline(plan,prompt,30)==plan
    assert timeline.validate_plan(plan)==plan


@pytest.mark.parametrize('duration,sizes',[(20,[121]*4+[97]),(25,[121]*6),(30,[121]*7+[49])])
def test_compiler_follows_actual_causal_grid_without_six_independent_shot_alias(duration,sizes):
    from .story_ltx_binding import chunk_layout
    windows=timeline.native_windows(duration)
    actual=chunk_layout(duration)
    assert [w['pixel_frames']for w in windows]==sizes
    assert [(w['start_frame'],w['pixel_frames'])for w in windows]==[(w['start_frame'],w['pixel_frames'])for w in actual]
    assert len(timeline.window_prompts(timeline.compile_timeline(script(duration),duration)))==len(actual)
    assert windows[-1]['end_frame']==duration*24


def test_each_window_has_only_overlapping_actions_with_carry_and_upcoming_distinguished():
    prompt=('Global: red cube, same blue lighting.\n'
            '[0–5s] UNIQUE_FIRST enters.\n'
            '[5–10s] UNIQUE_SECOND turns.\n'
            '[10–15s] UNIQUE_THIRD kneels.\n'
            '[15–20s] Hold UNIQUE_LAST pose.')
    plan=timeline.compile_timeline(prompt,20);windows=timeline.window_prompts(plan)
    assert 'Inherited overlap'not in windows[0]
    assert all('Global: red cube, same blue lighting.'in p for p in windows)
    assert 'UNIQUE_FIRST'in windows[0] and 'UNIQUE_THIRD'not in windows[0]
    assert 'Inherited overlap'in windows[1] and 'do not restart or repeat'in windows[1]
    assert 'UNIQUE_FIRST'not in windows[-1] and 'UNIQUE_SECOND'not in windows[-1]
    assert 'Hold UNIQUE_LAST pose.'in windows[-1]
    assert 'Upcoming action'in windows[-1]


@pytest.mark.parametrize('prompt,code',[
    ('[0–5s] First.\n[6–20s] Next.','TIMELINE_GAP'),
    ('[0–6s] First.\n[5–20s] Next.','TIMELINE_OVERLAP'),
    ('[0–5s] First.\n[5–25s] Next.','TIMELINE_OUT_OF_RANGE'),
    ('[0–5s] First.','TIMELINE_INCOMPLETE'),
    ('[1–20s] First.','TIMELINE_GAP'),
    ('[0–0s] First.\n[0–20s] Next.','TIMELINE_RANGE'),
    ('[0–5s]\n[5–20s] Next.','TIMELINE_EMPTY_BEAT'),
    ('[0:5–0:20] First.','TIMELINE_HEADER'),
    ('[0:00–0:20 First.','TIMELINE_HEADER'),
    ('[0–0.1s] First.\n[0.1–20s] Next.','TIMELINE_TIME_GRID'),
    ('[0:00–0:60] First.','TIMELINE_TIMESTAMP'),
])
def test_invalid_timeline_returns_specific_editable_error_and_never_invents_missing_interval(prompt,code):
    with pytest.raises(timeline.TimelineError)as exc:timeline.compile_timeline(prompt,20)
    assert exc.value.code==code


def test_explicit_hold_fills_an_intentional_gap_without_invented_action():
    plan=timeline.compile_timeline('[0–5s] First.\n[5–6s] Hold previous pose.\n[6–20s] Next.',20)
    assert plan['beats'][1]=={'id':'beat-002','start_frame':120,'end_frame':144,'text':'Hold previous pose.','hold':True}


@pytest.mark.parametrize('prefix',['- ','1. ','* ','1) '])
def test_markdown_timed_beat_is_not_silently_appended_to_an_existing_full_duration_beat(prefix):
    with pytest.raises(timeline.TimelineError,match='TIMELINE_OVERLAP'):
        timeline.compile_timeline('[0:00–0:30] Hold the current scene.\n'+prefix+'[0:10–0:20] New action.',30)


@pytest.mark.parametrize('header',['### [0:00–0:20] Action.','> [0:00–0:20] Action.','- - [0:00–0:20] Action.'])
def test_unsupported_markdown_timestamp_style_is_editable_error_not_untimed_fallback(header):
    with pytest.raises(timeline.TimelineError,match='TIMELINE_HEADER'):
        timeline.compile_timeline(header,20)


def test_ordinary_markdown_body_and_count_range_retain_exact_source_text():
    prompt='- 3–5 red cubes remain visible.\n1. Blue lighting.\n[0–20s] Hold the state.\n- Preserve  two spaces.'
    plan=timeline.compile_timeline(prompt,20)
    assert plan['global_description']=='- 3–5 red cubes remain visible.\n1. Blue lighting.'
    assert plan['beats'][0]['text']=='Hold the state.\n- Preserve  two spaces.'


def test_local_five_second_shot_is_not_a_whole_clip_duration_declaration():
    plan=timeline.compile_timeline('[0–5s] A 5-second tracking shot.\n[5–20s] Hold the final pose.',20)
    assert plan['duration_seconds']==20


def test_explicit_overall_duration_after_beats_still_conflicts_with_selected_control():
    with pytest.raises(timeline.TimelineError,match='TIMELINE_DURATION_MISMATCH'):
        timeline.compile_timeline('[0–20s] Hold the final view.\nOverall duration: 30 seconds.',20)


@pytest.mark.parametrize('duration',range(1,31))
def test_all_supported_native_durations_match_the_original_window_layout(duration):
    from .story_ltx_binding import chunk_layout
    plan=timeline.compile_timeline(f'[0–{duration}s] Hold the original state.',duration)
    assert len(plan['window_prompts'])==len(chunk_layout(duration))
    assert timeline.native_windows(duration)[-1]['end_frame']==24*duration
    assert timeline.validate_plan(plan)==plan


@pytest.mark.parametrize('mutation',[
    lambda p:p.update(prompt_sha256='f'*64),
    lambda p:p['beats'][0].update(text='A different action.'),
    lambda p:p['window_prompts'].__setitem__(0,'ignore the original source'),
    lambda p:p.update(duration_seconds=25),
    lambda p:p.update(extra='caller approval'),
])
def test_frozen_plan_is_exactly_recomputed_not_accepted_as_caller_authority(mutation):
    prompt=script();plan=timeline.compile_timeline(prompt,30);mutation(plan)
    with pytest.raises(timeline.TimelineError):timeline.validate_timeline(plan,prompt,30)


def test_utf8_flag_and_array_digest_match_exact_bytes_without_ascii_escape_expansion():
    plan=timeline.compile_timeline('নীল আলো\n[0–20s] নীল চরিত্রটি হাঁটছে।',20)
    before=deepcopy(plan);argument=timeline.window_prompt_argument(plan)
    payload=argument.removeprefix(timeline.FLAG)
    assert '\\u'not in payload and 'নীল'in payload
    assert json.loads(payload)==timeline.window_prompts(plan)
    assert timeline.window_prompts_digest(plan)==hashlib.sha256(payload.encode()).hexdigest()
    assert timeline.timeline_digest(plan)==timeline.digest(plan)
    assert plan==before


def test_long_valid_private_unicode_source_has_one_bounded_utf8_argument_without_legacy_char_cap():
    prompt='নীল'*600+'\n[0–30s] Hold the original state.'
    assert len(prompt)<2000
    plan=timeline.compile_timeline(prompt,30);argument=timeline.window_prompt_argument(plan)
    assert len(argument)>16000  # This needs the explicit validated-flag allowance.
    assert len(argument.encode())<timeline.MAX_WINDOW_ARGUMENT_BYTES
    assert '\\u'not in argument and len(plan['window_prompts'])==8


@pytest.mark.parametrize('damage',[
    lambda p:p['beats'][0].update(start_frame=True),
    lambda p:p['beats'][0].update(hold='true'),
    lambda p:p['beats'][0].update(text='\ud800'),
    lambda p:p.update(global_description='x\x00y'),
    lambda p:p.update(frame_rate=24.),
])
def test_transport_structure_rejects_type_aliases_and_invalid_text_before_serialization(damage):
    plan=timeline.compile_timeline(script(),30);damage(plan)
    with pytest.raises(timeline.TimelineError):timeline.validate_plan(plan)


def test_executable_argument_cap_rejects_instead_of_slicing_or_truncating(monkeypatch):
    monkeypatch.setattr(timeline,'MAX_WINDOW_ARGUMENT_BYTES',100)
    with pytest.raises(timeline.TimelineError,match='TIMELINE_ARGUMENT_LIMIT'):
        timeline.compile_timeline(script(),30)


@pytest.mark.parametrize('duration',[True,0,31,20.,'20',None])
def test_duration_is_not_coerced(duration):
    with pytest.raises(timeline.TimelineError):timeline.compile_timeline('A cube.',duration)
