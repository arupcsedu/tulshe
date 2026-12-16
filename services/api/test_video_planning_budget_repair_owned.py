"""Length repair over owned CPU PostgreSQL; all model/source output is synthetic.

Root invokes this module through the disposable owned_postgres wrapper. No
renderer, native engine, external source transport or main database is used.
"""
import json

import pytest

from . import billing, db, video_planning as planning
from .test_operations import environment
from .test_video_planning_owned import (
    _owned_database_boundary, world, create, request, status, row, counts,
    finish_stage, approve,
)
from services.research.video_grounding import ground_context as _original_ground_context
from services.research.test_video_grounding import FixtureFetcher


BRIEF = ('Cinematic science-fiction action.\nAction & Camera Movement: '+
         'An unnamed hero evades a biomechanical monster while debris falls. '*19+'No still shots.')
CREATIVE_CONTEXT = {'kind': 'creative', 'entities': [], 'research_queries': [],
                    'user_constraints': ['paraphrased scene requirements'],
                    'explicit_alternate_history': False, 'uncertainties': []}


@pytest.fixture
def creative_world(world):
    # Build the empty packet through the genuine bounded policy validator,
    # with an explicit fixture fetcher that makes zero transport calls.
    fetcher = FixtureFetcher()
    packet = _original_ground_context({}, fetcher=fetcher)
    assert fetcher.calls == [] and packet['sources'] == packet['facts'] == []
    world['packet'].clear();world['packet'].update(packet)
    return world


def synthetic_plan(*, over_limit):
    actions = [
        'An unnamed hero charges glowing gauntlets in a ruined street.',
        'A low camera orbits as the hero leaps away from falling rubble.',
        "The hero dodges the three-headed machine's energy blast.",
        "The hero fires a blue beam at the machine's center head.",
        'A shockwave scatters concrete across the empty street.',
        'The hero lands as drifting smoke settles around the machine.',
    ]
    descriptions = ['The unnamed hero leaps past the monster as debris falls. '*9] * 6 if over_limit else actions
    assert all(0 < len(value) <= 700 for value in descriptions)
    if over_limit:
        assert sum(map(len, descriptions)) > 2000
    return {'selected_fact_ids': [], 'creative_choices': [], 'corrections': [], 'unresolved_questions': [],
            'scenes': [{'index': index, 'duration_seconds': 5, 'description': description,
                        'fact_ids': [], 'creative_choice_ids': []}
                       for index, description in enumerate(descriptions)]}


def length_failure(env, capability):
    response = create(env, body=request(prompt=BRIEF, capability_id=capability,
                                       parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 30}, reference_asset_id='imageA'))
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    finish_stage(env, ident, 'context', malformed=json.dumps(CREATIVE_CONTEXT))
    assert planning._advance(ident) is True
    assert env['captures'] == [{}]
    job = finish_stage(env, ident, 'planner', malformed=json.dumps(synthetic_plan(over_limit=True)))
    value = status(env, ident);payload = row(ident)['payload']
    assert value['state'] == 'repairing' and value['proposal'] is None and value['error'] is None
    assert payload['repair_used'] is True and payload['next_stage'] == 'repair'
    assert payload['repair_scene_descriptions'] == [scene['description'] for scene in synthetic_plan(over_limit=True)['scenes']]
    assert value['critic']['verdict'] == 'revise'
    assert value['critic']['issues'][0]['code'] == 'video_prompt_length'
    assert value['critic']['checked_fact_ids'] == []
    assert next(stage for stage in value['stages'] if stage['id'] == 'planner')['status'] == 'failed'
    assert value['budget']['model_calls_used'] == 2 and value['budget']['charged_credits'] == 40
    assert value['budget']['reserved_credits'] == 0 and value['approved_prompt'] is None
    assert approve(env, value, 'A hero moves.').status_code == 409
    with db.transaction() as conn:
        original = conn.execute('SELECT * FROM jobs WHERE id=%s', (job['id'],)).fetchone()
        assert original['state'] == 'completed' and original['charged_credits'] == 20
        assert json.loads(original['output_text']) == synthetic_plan(over_limit=True)
        assert conn.execute('SELECT count(*) n FROM journals WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 2
        assert conn.execute("SELECT count(*) n FROM jobs WHERE payload->>'mode'='video'").fetchone()['n'] == 0
    return ident


@pytest.mark.parametrize('capability', ['video-wan22', 'video-ltx25'])
def test_overlong_initial_plan_gets_one_new_repair_and_final_critic_before_approval(creative_world, capability):
    env = creative_world;ident = length_failure(env, capability)
    finish_stage(env, ident, 'repair', malformed=json.dumps(synthetic_plan(over_limit=False)))
    pending = status(env, ident)
    assert pending['state'] == 'critiquing' and pending['critic'] is None
    assert row(ident)['payload']['next_stage'] == 'finalcritic'
    assert 'repair_scene_descriptions' not in row(ident)['payload']
    with db.transaction() as conn:
        repair = conn.execute("SELECT j.payload FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s AND s.stage='repair'", (ident,)).fetchone()['payload']
        repair_prompt = repair['input']['prompt']
        assert 'previous_scene_descriptions' in repair_prompt
        assert synthetic_plan(over_limit=True)['scenes'][0]['description'].strip() in repair_prompt
    assert len(pending['proposal']['compiled_prompt']) <= 2000
    assert 'No still shots' in pending['proposal']['compiled_prompt']
    assert approve(env, pending).status_code == 409
    finish_stage(env, ident, 'finalcritic', malformed=json.dumps({'verdict': 'pass', 'issues': [], 'checked_fact_ids': []}))
    value = status(env, ident)
    assert value['state'] == 'ready' and value['critic']['verdict'] == 'pass'
    assert value['budget']['model_calls_used'] == 4 and value['budget']['charged_credits'] == 80
    assert value['budget']['reserved_credits'] == 0
    assert counts(ident) == {'stages': 4, 'jobs': 4, 'quotes': 4}
    with db.transaction() as conn:
        stages = conn.execute('SELECT stage FROM video_prompt_plan_stages WHERE plan_id=%s ORDER BY created_at', (ident,)).fetchall()
        assert [item['stage'] for item in stages] == ['context', 'planner', 'repair', 'finalcritic']
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['available_credits'] == env['initial'] - 80 and wallet['held_credits'] == 0
    response = approve(env, value);assert response.status_code == 200, response.text
    assert response.json()['state'] == 'approved'
    before = counts(ident)
    assert planning._advance(ident) is False and counts(ident) == before


@pytest.mark.parametrize('capability', ['video-wan22', 'video-ltx25'])
def test_repair_that_is_still_overlong_blocks_without_a_second_repair(creative_world, capability):
    env = creative_world;ident = length_failure(env, capability)
    finish_stage(env, ident, 'repair', malformed=json.dumps(synthetic_plan(over_limit=True)))
    value = status(env, ident)
    assert value['state'] == 'blocked' and value['proposal'] is None
    assert value['error']['code'] == 'VIDEO_PLAN_PROMPT_LIMIT'
    assert value['budget']['model_calls_used'] == 3 and value['budget']['charged_credits'] == 60
    assert value['budget']['reserved_credits'] == 0
    assert approve(env, value, 'A hero moves.').status_code == 409
    before = counts(ident)
    assert before == {'stages': 3, 'jobs': 3, 'quotes': 3}
    assert planning._advance(ident) is False and planning._advance(ident) is False
    assert counts(ident) == before
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM video_prompt_plan_stages WHERE plan_id=%s AND stage='repair'", (ident,)).fetchone()['n'] == 1
        wallet = billing.credits(conn, 'workspaceA', 'creator')
        assert wallet['available_credits'] == env['initial'] - 60 and wallet['held_credits'] == 0


def test_other_invalid_planner_output_does_not_get_a_length_repair(creative_world):
    env = creative_world
    response = create(env, body=request(prompt=BRIEF, capability_id='video-ltx25', parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 30}))
    assert response.status_code == 202, response.text
    ident = response.json()['id']
    finish_stage(env, ident, 'context', malformed=json.dumps(CREATIVE_CONTEXT))
    assert planning._advance(ident) is True
    finish_stage(env, ident, 'planner', malformed='not JSON')
    value = status(env, ident)
    assert value['state'] == 'blocked' and row(ident)['payload']['repair_used'] is False
    assert value['budget']['model_calls_used'] == 2 and value['budget']['charged_credits'] == 40
    before = counts(ident)
    assert planning._advance(ident) is False and counts(ident) == before


@pytest.mark.parametrize('question_resolved', [True, False])
def test_critic_cannot_waive_questions_and_only_one_repair_can_resolve_them(creative_world, question_resolved):
    env = creative_world
    created = create(env, body=request(prompt=BRIEF, capability_id='video-ltx25', parameters={'resolution':'480p','aspect_ratio':'16:9','duration_seconds': 30}))
    ident = created.json()['id']
    finish_stage(env, ident, 'context', malformed=json.dumps(CREATIVE_CONTEXT))
    assert planning._advance(ident) is True
    candidate = synthetic_plan(over_limit=False)
    question = 'Is additional reference information required?'
    candidate['unresolved_questions'] = [question]
    finish_stage(env, ident, 'planner', malformed=json.dumps(candidate))
    finish_stage(env, ident, 'critic', malformed=json.dumps({'verdict': 'pass', 'issues': [], 'checked_fact_ids': []}))
    current = status(env, ident)
    assert current['state'] == 'repairing' and current['budget']['charged_credits'] == 60
    assert current['proposal']['unresolved_questions'] == [question]
    assert current['critic']['verdict'] == 'revise' and row(ident)['payload']['repair_used'] is True
    assert approve(env, current).status_code == 409
    repaired = synthetic_plan(over_limit=False)
    repaired['unresolved_questions'] = [] if question_resolved else [question]
    finish_stage(env, ident, 'repair', malformed=json.dumps(repaired))
    current = status(env, ident)
    assert current['state'] == 'critiquing' and current['critic'] is None
    assert approve(env, current).status_code == 409
    with db.transaction() as conn:
        repair = conn.execute("SELECT j.payload FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s AND s.stage='repair'", (ident,)).fetchone()['payload']
        assert 'previous_unresolved_questions' in repair['input']['prompt'] and question in repair['input']['prompt']
    finish_stage(env, ident, 'finalcritic', malformed=json.dumps({'verdict': 'pass', 'issues': [], 'checked_fact_ids': []}))
    current = status(env, ident)
    assert current['state'] == ('ready' if question_resolved else 'blocked')
    assert current['budget']['model_calls_used'] == 5 and current['budget']['charged_credits'] == 100
    assert current['budget']['reserved_credits'] == 0
    assert counts(ident) == {'stages': 5, 'jobs': 5, 'quotes': 5}
    if not question_resolved:
        assert current['error']['code'] == 'VIDEO_PLAN_CRITIC_QUESTIONS'
        assert current['proposal']['unresolved_questions'] == [question]
        assert approve(env, current).status_code == 409
    before = counts(ident)
    assert planning._advance(ident) is False and counts(ident) == before
