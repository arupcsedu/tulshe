"""Pure Auto decisions: no database, model, GPU, network or preparation work."""
from copy import deepcopy

import pytest
from fastapi import HTTPException

from . import routing


def cap(ident, mode, *, ready=True, **extra):
    task = routing.MODE_TASKS[mode]
    return dict(id=ident, mode=mode, route='native-public-model', external=False,
                environment_profile='gpu-staging', available=ready,
                readiness='staging_qualified' if ready else 'blocked',
                inputs=['text'], outputs=[routing.TASK_OUTPUTS[task]],
                unavailable_code=None if ready else 'route_unavailable', **extra)


def request(group, **extra):
    return {'capability_id':'auto', 'mode_group':group, 'difficulty':'standard', **extra}


@pytest.fixture(autouse=True)
def native_installation(monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')


@pytest.mark.parametrize('group,mode,ident', [
    ('text','text','text-qwen35-9b'), ('music','song','song-acestep15'),
    ('image','image','image-flux-klein'), ('video','video','video-kandinsky-native720'),
])
def test_available_real_route_produces_the_selected_task(group, mode, ident):
    real = cap(ident, mode)
    fixture = cap(routing.ROUTES[routing.MODE_TASKS[mode]]['standard'][-1], mode)
    if fixture['id']==ident:fixture['id']+='-fixture'
    fixture.update(environment_profile='cpu-dev', route='native-codec-fixture')
    chosen, meta = routing.resolve([fixture, real], request(group))
    assert chosen == real
    assert meta['task_type'] == routing.MODE_TASKS[mode]
    assert routing.TASK_OUTPUTS[meta['task_type']] in chosen['outputs']


def test_active_native720_wins_over_cold_sd_and_special_video_remains_explicit():
    cold = cap('video-kandinsky6-lite', 'video', ready=False,
               preparation={'available':True,'profile_id':'kandinsky6-lite-video-v1'})
    active = cap('video-kandinsky-native720','video', auto_eligible=True)
    special = cap('video-kandinsky-native1080','video',auto_eligible=False)
    assert routing.resolve([cold, special, active],request('video'))[0] == active
    assert routing.resolve([cold, special, active],dict(capability_id=special['id']))[0] == special


def test_ready_alternative_public_text_beats_cold_preferred_text():
    cold=cap('text-qwen35-9b','text',ready=False,preparation={'available':True,'profile_id':'qwen35-9b-plain-v1'})
    active=cap('text-qwen38-27b','text')
    assert routing.resolve([cold,active],request('text'))[0] == active


def test_cold_public_model_is_advertised_but_cannot_quote_until_ready():
    cold=cap('text-qwen35-9b','text',ready=False,preparation={'available':True,'profile_id':'qwen35-9b-plain-v1'})
    trained=cap('text-trained-smollm','text');trained['route']='trained-smollm-cpu'
    rows=[trained,cold]; original=deepcopy(rows)
    row=next(row for row in routing.preview(rows)['auto_routes'] if row['mode_group']=='text' and row['difficulty']=='standard')
    assert row['capability_id']==cold['id'] and row['available'] is False
    with pytest.raises(HTTPException) as error:routing.resolve(rows,request('text'))
    assert error.value.status_code==503
    assert rows==original
    ready={**cold,'available':True,'readiness':'staging_qualified'}
    assert routing.resolve([trained,ready],request('text'))[0]['id']==cold['id']


@pytest.mark.parametrize('change',[
    {'external':True}, {'auto_eligible':False}, {'outputs':['text']},
    {'mode':'speech'}, {'conditioning':{'reference_image':'required'}},
    {'supports_reference_images':True},
])
def test_music_auto_never_uses_wrong_output_external_or_opt_in_route(change):
    wrong={**cap('song-acestep15','song'),**change}
    with pytest.raises(HTTPException):routing.resolve([wrong],request('music'))


def test_native_installation_never_silently_uses_successful_codec_fixtures(monkeypatch):
    fixture=cap('song-standard','song');fixture.update(environment_profile='cpu-dev',route='native-codec-fixture')
    with pytest.raises(HTTPException) as error:routing.resolve([fixture],request('music'))
    assert error.value.status_code==503
    monkeypatch.delenv('TULSHE_GPU_PROFILE')
    chosen,meta=routing.resolve([fixture],request('music'))
    assert chosen==fixture and 'does not generate requested music' in meta['limitation']


def test_brief_does_not_upgrade_or_bypass_an_explicit_research_egress_gate():
    deep=cap('research-live-deep','deep_research')
    gated=cap('research-live-brief','research_brief',auto_eligible=False)
    with pytest.raises(HTTPException):routing.resolve([deep,gated],request('research'))
    with pytest.raises(HTTPException):routing.resolve([deep,gated],request('research',difficulty='advanced'))


def test_research_auto_keeps_disclosed_private_corpus_even_with_live_sources_and_native_profile():
    frozen=cap('research-brief','research_brief');frozen.update(route='fixture-sglang',environment_profile='cpu-dev')
    live=cap('research-live-brief','research_brief');live['route']='wikipedia-readonly'
    web=cap('research-web-brief','research_brief');web['route']='approved-web-readonly'
    primary=cap('research-primary-brief','research_brief');primary['route']='approved-web-readonly'
    chosen,metadata=routing.resolve([live,web,primary,frozen],request('research'))
    assert chosen==frozen and 'frozen' in metadata['reason']
    assert routing.resolve([live,web,primary,frozen],dict(capability_id=web['id']))[0]==web


def test_preview_and_resolution_freeze_the_same_exact_task_and_model():
    ready=cap('video-kandinsky-native720','video',auto_eligible=True)
    row=next(row for row in routing.preview([ready])['auto_routes'] if row['mode_group']=='video' and row['difficulty']=='standard')
    chosen,meta=routing.resolve([ready],request('video'))
    assert chosen['id']==row['capability_id'] and meta['task_type']==row['task_type']=='video'
    assert meta['reason']==row['reason'] and meta['version']==routing.VERSION
