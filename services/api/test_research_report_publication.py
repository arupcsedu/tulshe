"""Pure publication-boundary checks; no application database or model call."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from .research_report import report_digest,selected,validate_publication
from services.research.engine import ResearchError

ROOT=Path(__file__).resolve().parents[2]


def fixture():
    rows=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())['snapshots']
    return deepcopy(next(row['value'] for row in rows if row['id']=='structured-research-report'))


def quote(route='fixture-sglang'):
    return {'route':route,'mode':'research_brief','environment_profile':'cpu-dev','limits':{'searches':12,'pages':10,'tokens':12000},'parameters':{}}


def test_valid_frozen_organized_evidence_and_legacy_selection_are_distinct():
    report=fixture();assert selected(quote(),{'report':report})
    validate_publication(quote(),{'report':report})
    del report['sections'];del report['layout_version']
    assert not selected(quote(),{'report':report})
    assert selected(quote('approved-web-readonly'),{'report':report})


def test_report_snapshot_binds_all_retained_evidence_even_if_layout_is_removed():
    report=fixture();before=report_digest({'report':report})
    assert report_digest({'report':dict(reversed(list(report.items())))})==before
    del report['sections'];del report['layout_version']
    assert report_digest({'report':report})!=before
    with pytest.raises(ResearchError):report_digest({'report':None})


@pytest.mark.parametrize('route',['fixture-sglang','wikipedia-readonly','wikipedia-qwen38-research','approved-web-readonly'])
def test_new_accepted_research_release_cannot_downgrade_to_legacy_before_publication(route):
    from services.research.report import REPORT_RELEASES
    report=fixture();del report['sections'];del report['layout_version']
    accepted={**quote(route),'release_id':REPORT_RELEASES[route]}
    assert selected(accepted,{'report':report})
    with pytest.raises(ResearchError,match='requires verified report sections'):validate_publication(accepted,{'report':report})


def test_approved_web_opaque_release_retains_versioned_pipeline_layout_authority():
    from services.research.report import WEB_RELEASE
    report=fixture();del report['sections'];del report['layout_version']
    accepted={**quote('approved-web-readonly'),'release_id':'approved-web-reviewed-profile-'+'a'*12,
        'research_web_pins':{'pipeline_release_id':WEB_RELEASE}}
    assert selected(accepted,{'report':report})
    with pytest.raises(ResearchError,match='requires verified report sections'):validate_publication(accepted,{'report':report})


@pytest.mark.parametrize('fault',['reference','digest','quote','unknown-route','wrong-mode','one-layout-field'])
def test_organized_publication_rejects_changed_evidence_or_authority(fault):
    report=fixture();accepted=quote()
    if fault=='reference':report['sections'][1]['claim_ids']=['unknown']
    elif fault=='digest':report['sources'][0]['digest']='0'*64
    elif fault=='quote':report['claims'][0]['text']='A fact absent from the captured source'
    elif fault=='unknown-route':accepted['route']='caller-supplied-engine'
    elif fault=='wrong-mode':accepted['mode']='text'
    else:del report['layout_version']
    with pytest.raises(ResearchError):validate_publication(accepted,{'report':report})


def test_wikipedia_routes_retain_source_scope_and_model_component_pins():
    report=fixture();source=report['sources'][0]
    source['url']=source['canonical_url']='https://en.wikipedia.org/wiki/Fixture'
    validate_publication(quote('wikipedia-readonly'),{'report':report})
    from services.research.model import component_pins
    pins=component_pins();accepted={**quote('wikipedia-qwen38-research'),'research_model_pins':pins}
    report['component_pins']=pins
    from services.research.relations import annotate
    report['evidence_relations']=annotate(report['sources'],report['claims'])
    validate_publication(accepted,{'report':report})
    changed=deepcopy(accepted);changed['research_model_pins']['pipeline_digest']='0'*64
    with pytest.raises(ResearchError):validate_publication(changed,{'report':report})
    source['url']='https://unapproved.example.test/evidence'
    with pytest.raises(ResearchError):validate_publication(quote('wikipedia-readonly'),{'report':report})


@pytest.mark.parametrize('fault',['attempt-count','declared-limit','boolean','no-page','no-search','evidence-units','parameter-ceiling'])
def test_retained_organized_report_cannot_expand_or_erase_accepted_budget(fault):
    report=fixture();accepted=quote()
    if fault=='attempt-count':report['budget']['searches_used']=13
    elif fault=='declared-limit':report['budget']['pages_limit']=11
    elif fault=='boolean':report['budget']['pages_used']=True
    elif fault=='no-page':report['budget']['pages_used']=0
    elif fault=='no-search':report['budget']['searches_used']=0
    elif fault=='evidence-units':report['budget']['tokens_used']=0
    else:accepted['parameters']['max_searches']=0
    with pytest.raises(ResearchError):validate_publication(accepted,{'report':report})
