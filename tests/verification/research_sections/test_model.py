"""Actual research orchestration with explicit injected model/network fixtures."""
from copy import deepcopy
import json

import httpx
import pytest

from .fixtures import assert_layout

PASSAGES = {
    1: 'Example Observatory was founded in 1901. This is independent synthetic timeline evidence.',
    2: 'The synthetic experiment uses a controlled laboratory measurement method.',
}


def model_fixture():
    from services.research.live import run_live_research
    calls, requests = [], []
    vector = [1.] + [0.] * 1023
    def handle(request):
        requests.append(request)
        if request.url.path == '/w/api.php':
            return httpx.Response(200, json={'query': {'search': [
                {'pageid': number, 'title': 'Synthetic ' + str(number)} for number in PASSAGES]}})
        number = int(request.url.path.rsplit('/', 1)[1].rsplit(' ', 1)[1])
        return httpx.Response(200, json={'pageid': number, 'revision': 42 + number,
            'extract': PASSAGES[number], 'content_urls': {'desktop': {'page': 'https://en.wikipedia.org/wiki/Synthetic_' + str(number)}}})
    def retrieve(*args, **kwargs):
        return run_live_research(*args, **kwargs, _transport=httpx.MockTransport(handle), _resolver=lambda host: None)
    def generate(prompt, parameters, **kwargs):
        calls.append(kwargs['request_id'])
        value = {'queries': []} if kwargs['request_id'].endswith(':plan') else {'findings': [
            {'source_id': 'wiki_en_1', 'quote': PASSAGES[1], 'section': 'timeline'},
            {'source_id': 'wiki_en_2', 'quote': PASSAGES[2], 'section': 'methods'},
        ]}
        return {'text': json.dumps(value), 'usage': {'input_tokens': 100,
            'output_tokens': 40, 'authoritative': True}}
    def embed(values, **kwargs):
        return {'vectors': [deepcopy(vector) for _ in values],
                'usage': {'input_tokens': len(values) * 10, 'inputs': len(values)}}
    def rerank(query, docs, **kwargs):
        return {'scores': [.9] * len(docs), 'usage': {'input_tokens': len(docs) * 20, 'pairs': len(docs)}}
    return {'_generate': generate, '_retrieve': retrieve, '_embed': embed, '_rerank': rerank}, calls, requests


@pytest.mark.parametrize('mode', ['research_brief', 'deep_research'])
def test_model_organization_uses_only_original_two_stages_and_recovers_without_inference(mode):
    from services.research.model import run_model_research
    fixture, calls, requests = model_fixture()
    saved = {}
    def intent(stage, request_hash, pins):
        return {'state': 'completed', **deepcopy(saved[stage])} if stage in saved else {'state': 'new'}
    def complete(stage, request_hash, pins, result, usage):
        saved[stage] = {'result': deepcopy(result), 'usage': deepcopy(usage)}
    for attempt in range(2):
        report = run_model_research('Synthetic observatory measurement', mode,
            job_id='independent-research-section-' + mode, workspace_id='independent_sections',
            model_intent=intent, model_result=complete, **fixture)
        assert_layout(report)
        assert report['coverage'] == 'partial'
        assert report['qualification']['qualified'] is False and report['qualification']['human_audited'] is False
        assert report['qualification']['source_scope'] == 'English Wikipedia summaries only'
        assert report['audit']['paid_upstream_calls'] == 0
        assert len(report['model_stages']) == 2 and len(calls) == 2
        assert set(saved) == {'plan', 'synthesis'}
        assert report['budget']['searches_used'] == 1 and report['budget']['pages_used'] == 2
        assert all(stage['usage']['total_tokens'] == 140 for stage in report['model_stages'])
        if attempt:
            assert all(stage['state'] == 'checkpoint_recovered' for stage in report['model_stages'])
    assert all(request.url.host == 'en.wikipedia.org' and request.method == 'GET' for request in requests)


@pytest.mark.parametrize('section', ['unknown', 'executive_summary', 'discrepancies', 'limitations', None, True])
def test_model_cannot_author_new_facts_or_privileged_section_kinds(section):
    from services.research.model import checked_selection
    with pytest.raises(ValueError):
        checked_selection({'findings': [{'source_id': 'wiki_en_1', 'quote': PASSAGES[1], 'section': section}]}, 6)
