"""Injected source/model/checkpoint contracts; no live source or human approval."""
from copy import deepcopy
import hashlib

import pytest

from . import source_selection as selection
from . import web_reasoning as protocol
from .engine import ResearchError, run_research
from .test_web_reasoning import Checkpoint, Model, QUESTION, USAGE, mocked_api_crypto


PINS = {'mechanics_only': True, 'language_model': {}, 'text_profile_sha256': None,
        'semantic_policy': selection.POLICY}
CHOICE = {'sections': [{'kind': 'overview', 'claim_ids': ['claim_2', 'claim_1']}], 'open_questions': []}


def capture():
    # Original fixture prose, deliberately distinct from the adversarial legacy
    # fixture containing an inert URL. Neither corpus has live-source authority.
    corpus = [
        {'id': 'fixture_maps', 'title': 'Original fictional archive maps',
         'url': 'https://evidence.example.test/maps',
         'passage': 'The fictional Amber Archive stores its maps in the north room. The inventory date remains unknown.'},
        {'id': 'fixture_access', 'title': 'Original fictional archive access',
         'url': 'https://mirror.example.test/access',
         'passage': 'The fictional Amber Archive permits supervised map access on weekday mornings. This policy does not cover holidays.'}]
    return run_research(QUESTION, corpus=corpus)


def run(model=None, checkpoint=None, report=None, pins=None):
    model = model or Model(value=CHOICE)
    checkpoint = checkpoint or Checkpoint()
    result = protocol.synthesize_capture(
        QUESTION, report or capture(), pins=PINS if pins is None else pins,
        job_id='original-frozen-job', workspace_id='original-frozen-workspace',
        intent=checkpoint.intent, complete=checkpoint.complete, generate=model, live_source=True)
    return result, model, checkpoint


def assert_binding(report, checkpoint):
    protocol.verify_completed_binding(QUESTION, report, PINS, checkpoint.row['result'], checkpoint.row['usage'])


def test_native_stage_can_select_ids_but_cannot_supply_factual_text():
    original = capture()
    report, model, checkpoint = run(report=original)
    assert len(model.calls) == checkpoint.completions == 1
    assert report['reasoning']['status'] == 'completed'
    assert report['reasoning']['version'] == selection.VERSION
    assert report['reasoning']['citation_check'] == selection.CITATION_CHECK
    assert report['reasoning']['semantic_verification'] == 'not_independently_assessed'
    assert report['reasoning']['source_quotation_bindings'] == protocol.quotation_bindings(QUESTION, original)
    assert report['reasoning']['value']['sections'][0]['paragraphs'] == [
        {'text': original['claims'][1]['text'], 'claim_ids': ['claim_2']},
        {'text': original['claims'][0]['text'], 'claim_ids': ['claim_1']}]
    assert report['summary'].startswith(selection.DISCLOSURE)
    assert report['plan']['synthesis'] == selection.SYNTHESIS
    assert not report['qualification']['qualified'] and not report['qualification']['human_audited']
    assert report['claims'] == original['claims'] and report['sources'] == original['sources']
    assert_binding(report, checkpoint)


@pytest.mark.parametrize('prose', [
    'Giant planets formed by a mechanism missing from this citation.',
    'The termination shock is the endpoint of the entire heliosphere.',
    'The latest measurements differ by 9 percent, without the historical date.',
])
def test_valid_claim_id_cannot_authorize_invented_factual_prose(prose):
    # These failure categories are denied structurally, without a science-specific blacklist.
    value = {'sections': [{'kind': 'overview', 'paragraphs': [
        {'text': prose, 'claim_ids': ['claim_1']}]}], 'open_questions': []}
    report, model, checkpoint = run(model=Model(value=value))
    assert report['reasoning']['status'] == 'rejected'
    assert prose not in report['summary']
    assert report['summary'] == capture()['summary']
    again, _, _ = run(model=model, checkpoint=checkpoint)
    assert again['reasoning']['status'] == 'rejected' and len(model.calls) == checkpoint.completions == 1


@pytest.mark.parametrize('mutation', ['text', 'question', 'duplicate_id', 'duplicate_section', 'unknown_id', 'extra_key'])
def test_model_wire_is_a_closed_selection_not_prose(mutation):
    value = deepcopy(CHOICE)
    if mutation == 'text':
        value['sections'][0]['text'] = capture()['claims'][0]['text']
    elif mutation == 'question':
        value['open_questions'] = ['Why is the unsupported claim true?']
    elif mutation == 'duplicate_id':
        value['sections'][0]['claim_ids'] = ['claim_1', 'claim_1']
    elif mutation == 'duplicate_section':
        value['sections'].append(deepcopy(value['sections'][0]))
    elif mutation == 'unknown_id':
        value['sections'][0]['claim_ids'] = ['unseen_claim']
    else:
        value['tool'] = 'fetch'
    report, _, checkpoint = run(model=Model(value=value))
    assert report['reasoning']['status'] == 'rejected' and checkpoint.completions == 1


def test_recovery_copies_original_bound_quotations_without_second_generation():
    report, model, checkpoint = run()
    again, _, _ = run(model=model, checkpoint=checkpoint)
    assert len(model.calls) == checkpoint.completions == 1
    assert again['summary'] == report['summary']
    assert again['reasoning']['value'] == report['reasoning']['value']
    assert again['model_stages'][0]['state'] == 'checkpoint_recovered'
    assert_binding(again, checkpoint)


@pytest.mark.parametrize('mutation', ['paragraph', 'binding', 'bound_hash', 'binding_order', 'citation_policy', 'summary', 'schema'])
def test_checkpoint_and_report_publication_recheck_exact_original_source_windows(mutation):
    report, _, checkpoint = run()
    changed = deepcopy(report)
    reasoning = changed['reasoning']
    if mutation == 'paragraph':
        reasoning['value']['sections'][0]['paragraphs'][0]['text'] += ' Invented inference.'
        reasoning['model_result_sha256'] = protocol.digest(reasoning['value'])
        changed['summary'] = protocol.interpreted_summary(reasoning['value'], pins=PINS)
    elif mutation == 'binding':
        reasoning['source_quotation_bindings'][0]['text'] = 'New source-like text.'
        reasoning['source_quotation_bindings'][0]['sha256'] = hashlib.sha256(b'New source-like text.').hexdigest()
    elif mutation == 'bound_hash':
        reasoning['source_quotation_bindings'][0]['sha256'] = '0' * 64
    elif mutation == 'binding_order':
        reasoning['source_quotation_bindings'].reverse()
    elif mutation == 'citation_policy':
        reasoning['citation_check'] = 'existing_verified_claim_ids_only'
    elif mutation == 'summary':
        changed['summary'] = 'Uncheckpointed findings.'
    else:
        reasoning['schema_sha256'] = protocol.digest(protocol.SCHEMA)
    with pytest.raises(ResearchError):
        assert_binding(changed, checkpoint)


def test_copied_quote_cannot_be_attributed_to_another_valid_claim():
    report, _, checkpoint = run()
    changed = deepcopy(report['reasoning']['value'])
    changed['sections'][0]['paragraphs'][0]['claim_ids'] = ['claim_1']
    with pytest.raises(ResearchError):
        selection.checked_value(changed, report['reasoning']['source_quotation_bindings'])


def test_live_stage_refuses_legacy_prose_policy_before_intent_or_generation():
    model = Model(value=CHOICE)
    checkpoint = Checkpoint()
    with pytest.raises(ResearchError) as error:
        run(model=model, checkpoint=checkpoint, pins={**PINS, 'semantic_policy': 'citation-bound-unreviewed-v1'})
    assert error.value.code == 'PROFILE_CHANGED'
    assert not model.calls and checkpoint.row is None


def test_exact_quote_contract_carries_long_source_window_without_paraphrasing():
    quote = 'The calibrated marker remains uncertain. ' * 15
    rows = selection.bindings([{'claim_id': 'long_claim', 'quote': quote}])
    value = selection.from_model({'sections': [{'kind': 'overview', 'claim_ids': ['long_claim']}], 'open_questions': []}, rows)
    assert 500 < len(quote) <= 640
    assert value['sections'][0]['paragraphs'][0]['text'] == quote
    assert selection.checked_value(value, rows) == value


@pytest.mark.parametrize('quote', ['url https://example.invalid/', 'control\ntext', 'x' * 641, '\ud800', ''])
def test_source_binding_uses_the_same_safe_scalar_contract_as_the_web(quote):
    with pytest.raises(ResearchError):
        selection.bindings([{'claim_id': 'claim_1', 'quote': quote}])


def test_one_stage_limits_and_authoritative_selection_usage_are_preserved():
    report, model, checkpoint = run()
    prompt, parameters, kwargs = model.calls[0]
    assert 'Do not write text, paragraphs, new facts' in prompt
    assert parameters == {'max_output_tokens': 1024, 'temperature': 0.0}
    assert kwargs['limits'] == {'input_tokens': 4000, 'output_tokens': 1024}
    assert report['model_stages'][0]['usage'] == {**USAGE, 'total_tokens': 380}
    assert_binding(report, checkpoint)


def test_api_checkpoint_join_uses_v2_source_bindings_and_namespace():
    from services.api import research_reasoning as publication
    report, _, checkpoint = run()
    usage = {**protocol._usage(checkpoint.row['usage']), 'scope': 'all_model_stages', 'unknown_stages': []}
    quote = {'workspace_id': 'original-frozen-workspace', 'input': {'prompt': QUESTION}, 'research_model_pins': PINS}
    row = {'stage_id': 'synthesis', 'workspace_id': quote['workspace_id'], 'request_hash': checkpoint.row['identity'],
           'pins': PINS, 'state': 'completed', 'result_ciphertext': {'mock': True}, 'usage': protocol._usage(checkpoint.row['usage'])}

    class DB:
        def execute(self, sql, params):
            assert params == ('original-frozen-job', quote['workspace_id'])
            return self

        def fetchall(self):
            return [row]

    contexts = []

    def opened(value, *, context):
        assert value == {'mock': True}
        contexts.append(context)
        return checkpoint.row['result']

    with mocked_api_crypto(opened):
        publication.validate_model_binding(quote, {'report': report, 'usage': usage}, conn=DB(), job_id='original-frozen-job')
    assert contexts == ['research-stage:original-frozen-workspace:original-frozen-job:synthesis']
