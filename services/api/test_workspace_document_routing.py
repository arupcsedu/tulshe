"""Local file routing must not reserve model tokens or dispatch web research."""
from copy import deepcopy

import pytest

from .catalog import workspace_document_capabilities
from .routing import resolve,preview
from .capacity import requirements


def catalog(plan='creator'):
    return [{'id':'research-brief','mode':'research_brief','route':'fixture-sglang','available':True,'readiness':'dev_ready'},
            {'id':'research-deep','mode':'deep_research','route':'fixture-sglang','available':plan!='free','readiness':'dev_ready'},
            *workspace_document_capabilities(plan,30)]


def body(**change):
    return {'capability_id':'auto','mode_group':'research','difficulty':'standard','input':{'prompt':'A private file question','asset_ids':['asset_local']},**change}


def test_auto_file_research_resolves_local_route_and_ordinary_questions_keep_prior_route():
    cap,metadata=resolve(catalog(),body())
    assert cap['id']=='research-documents-brief' and metadata['selection']=='auto'
    assert metadata['limitation'].startswith('Exact excerpts from selected workspace text files')
    cap,_=resolve(catalog(),body(input={'prompt':'A question without files'}))
    assert cap['id']=='research-brief'


def test_advanced_file_research_respects_plan_and_explicit_choice():
    cap,_=resolve(catalog(),body(difficulty='advanced'));assert cap['id']=='research-documents-deep'
    cap,metadata=resolve(catalog('free'),body(difficulty='advanced'));assert cap['id']=='research-documents-brief' and 'Brief limits' in metadata['limitation']
    cap,_=resolve(catalog(),body(capability_id='research-brief'));assert cap['id']=='research-brief'


def test_public_document_discovery_contains_pins_and_bounds_without_any_user_sources():
    rows=workspace_document_capabilities('creator',30)
    assert [row['price_credits'] for row in rows]==[80,350]
    assert all('document_sources' not in row and row['qualified'] is False and row['external'] is False for row in rows)
    assert all(row['research_document_pins']['source_scope']=='selected-workspace-text-v1' for row in rows)
    assert [row['limits']['max_passages'] for row in rows]==[12,24]
    assert len(preview(catalog())['document_auto_routes'])==3


def test_local_document_capacity_reserves_only_cpu_file_work(monkeypatch):
    from . import capacity
    monkeypatch.setattr(capacity,'physical_device',lambda _quote:None)
    for cap in workspace_document_capabilities('creator',30):
        row=requirements({**cap,'capability_id':cap['id']})
        assert row['pool_id']=='cpu-research' and row['task_queue']=='research'
        assert row['context_tokens']==row['estimated_gpu_millis']==0
        assert row['work_units']==1048576+cap['limits']['max_passages']*1600*4
