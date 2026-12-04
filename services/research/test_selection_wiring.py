"""Offline selection dispatch, prompt compatibility and dependency-pin guards."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.research import evidence_selection, frozen_reasoning, source_selection, web, web_reasoning as protocol
from services.research.engine import ResearchError


def captured():
    tail = 'The sample has a reported cycle of 41 seconds.'
    second = 'A separate sample has a reported cycle of 57 seconds.'
    long = 'Calibration background remains under review. ' * 20 + tail
    texts = [('first', 'Lamp Experiment', long), ('second', 'Rotor Experiment', second)]
    return {'sources': [{'id': ident, 'title': title, 'url': 'https://evidence.example.test/' + ident,
                         'passage': text, 'digest': hashlib.sha256(text.encode()).hexdigest()}
                        for ident, title, text in texts],
            'claims': [{'id': 'claim_' + ident, 'text': text, 'source_ids': [ident], 'supported': True, 'conflict': False}
                       for ident, _, text in texts],
            'evidence_relations': [{'id': 'original_cycle_pair', 'kind': 'possible_conflict', 'status': 'unresolved',
                                   'evidence': [{'source_id': 'first', 'quote': tail},
                                                {'source_id': 'second', 'quote': second}]}]}


def payload(prompt):
    return json.loads(prompt.rsplit('\n', 1)[-1])


def test_legacy_stage_never_calls_new_selection_helper(monkeypatch):
    report = captured()
    before = deepcopy(report)
    def forbidden(*args, **kwargs):
        raise AssertionError('Legacy interpretation must retain its original selector')
    monkeypatch.setattr(evidence_selection, 'select_claims', forbidden)
    rows = protocol._stage_evidence('Compare original sample cycle measurements.', report, selected_quotes=False)
    assert {row['claim_id'] for row in rows} == {'claim_first', 'claim_second'}
    assert report == before


def test_v2_stage_calls_new_helper_with_fixed_eight_item_budget(monkeypatch):
    report = captured()
    seen = []
    def selected(question, value, maximum):
        seen.append((question, value, maximum))
        return [value['claims'][1]]
    monkeypatch.setattr(evidence_selection, 'select_claims', selected)
    rows = protocol._stage_evidence('Describe original sample measurements.', report, selected_quotes=True)
    assert len(seen) == 1 and seen[0][1] is report and seen[0][2] == protocol.MAX_EVIDENCE == 8
    assert rows == [{'claim_id': 'claim_second', 'quote': report['claims'][1]['text'], 'source_ids': ['second']}]


def test_long_legacy_comparison_keeps_original_full_claim_context(monkeypatch):
    report = captured()
    monkeypatch.setattr(protocol, '_question_excerpt', lambda question, text: text[:640])
    prompt, _, _ = protocol.stage_input('Compare original sample cycle measurements.', report,
                                       pins={'semantic_policy': 'citation-bound-unreviewed-v1'})
    value = payload(prompt)
    assert len(value['source_comparisons']) == 1
    pieces = value['source_comparisons'][0]['evidence']
    assert len(pieces) == 2 and pieces[0]['quote'] == report['evidence_relations'][0]['evidence'][0]['quote']
    assert pieces[0]['quote'] not in value['evidence'][0]['quote']


def test_v2_comparison_cannot_leak_text_outside_its_metered_window(monkeypatch):
    report = captured()
    monkeypatch.setattr(protocol, '_question_excerpt', lambda question, text: text[:640])
    prompt, _, _ = protocol.stage_input('Compare original sample cycle measurements.', report,
                                       pins={'semantic_policy': source_selection.POLICY})
    value = payload(prompt)
    assert value['source_comparisons'] == []
    assert report['evidence_relations'][0]['evidence'][0]['quote'] not in prompt
    assert value['output_schema'] == source_selection.SCHEMA
    assert 'Do not write text, paragraphs, new facts' in prompt


def test_v2_comparison_context_contains_only_bound_ids_not_extra_factual_prose():
    report = captured()
    report['claims'][0]['text'] = report['evidence_relations'][0]['evidence'][0]['quote']
    prompt, _, _ = protocol.stage_input('Compare original sample cycle measurements.', report,
                                       pins={'semantic_policy': source_selection.POLICY})
    pieces = payload(prompt)['source_comparisons'][0]['evidence']
    assert all(set(piece) == {'claim_ids', 'source_id'} for piece in pieces)
    assert all(piece['claim_ids'] for piece in pieces)


def mutate_dependency(monkeypatch, name):
    original = Path.read_bytes
    parent = Path(protocol.__file__).parent
    def modified(path):
        result = original(path)
        return result + b'\n# isolated dependency drift\n' if path.parent == parent and path.name == name else result
    monkeypatch.setattr(Path, 'read_bytes', modified)


@pytest.mark.parametrize('dependency', ['curated.py', 'source_focus.py', 'evidence_selection.py', 'source_selection.py'])
def test_live_accepted_pins_reject_each_behavior_changing_selection_dependency(monkeypatch, dependency):
    profile = SimpleNamespace(id='original-fixture-profile', sha256='a' * 64)
    cfg = {'text_profile_sha256': 'b' * 64}
    accepted = protocol.component_pins(profile, cfg)
    monkeypatch.setenv(protocol.FLAG, '1')
    monkeypatch.setattr(web, 'load_profile', lambda **kwargs: profile)
    monkeypatch.setattr(protocol, 'model_configuration', lambda expected=None: cfg)
    assert protocol.assert_current(accepted) is profile
    mutate_dependency(monkeypatch, dependency)
    with pytest.raises(ResearchError) as error:
        protocol.assert_current(accepted)
    assert error.value.code == 'PROFILE_CHANGED'


@pytest.mark.parametrize('dependency', ['curated.py', 'source_focus.py', 'evidence_selection.py', 'source_selection.py'])
def test_frozen_accepted_pins_reject_shared_dependency_drift_without_live_access(monkeypatch, dependency):
    cfg = {'text_profile_sha256': 'b' * 64}
    accepted = frozen_reasoning.component_pins(cfg)
    monkeypatch.setenv(frozen_reasoning.FLAG, '1')
    monkeypatch.setattr(protocol, 'model_configuration', lambda expected=None: cfg)
    assert frozen_reasoning.assert_current(accepted) is cfg
    mutate_dependency(monkeypatch, dependency)
    with pytest.raises(ResearchError) as error:
        frozen_reasoning.assert_current(accepted)
    assert error.value.code == 'PROFILE_CHANGED'
