"""Pure effective catalog disclosure; no database or application startup."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from .catalog_terms import apply_workspace_retention


@pytest.mark.parametrize('workspace_days',[None,1,7,30,180,3650])
def test_workspace_disclosure_preserves_the_complete_catalog_and_never_extends_a_cap(workspace_days):
    feed=json.loads((Path(__file__).parents[2]/'contracts/fixtures/capabilities.json').read_text())
    original=deepcopy(feed)
    result=apply_workspace_retention(feed,workspace_days)
    assert feed==original and result is not feed
    assert result.keys()==feed.keys()
    assert {key:value for key,value in result.items() if key!='capabilities'}=={key:value for key,value in feed.items() if key!='capabilities'}
    assert [cap['id'] for cap in result['capabilities']]==[cap['id'] for cap in feed['capabilities']]
    for accepted,shown in zip(feed['capabilities'],result['capabilities']):
        assert shown is not accepted and shown.keys()==accepted.keys()
        if accepted.get('retention_days') is not None:
            assert shown['retention_days']==(accepted['retention_days'] if workspace_days is None else min(accepted['retention_days'],workspace_days))
        else:
            assert shown==accepted
        assert {key:value for key,value in shown.items() if key!='retention_days'}=={key:value for key,value in accepted.items() if key!='retention_days'}


def test_source_limits_and_workspace_overrides_remain_independent_between_requests():
    shared={'price_version':'unchanged','capabilities':[
        {'id':'source-limited','retention_days':3,'available':False,'research_web_pins':{'source_policy_digest':'a'*64}},
        {'id':'plan-limited','retention_days':30,'available':True,'limits':{'max_pages':10}},
    ],'routing':{'auto_routes':{'research':'plan-limited'}}}
    original=deepcopy(shared)
    short=apply_workspace_retention(shared,7)
    long=apply_workspace_retention(shared,3650)
    normal=apply_workspace_retention(shared,None)
    assert [cap['retention_days'] for cap in short['capabilities']]==[3,7]
    assert [cap['retention_days'] for cap in long['capabilities']]==[3,30]
    assert normal==shared==original
    assert short['capabilities'][0]['available'] is False
    short['capabilities'][0]['research_web_pins']['source_policy_digest']='changed-local-copy'
    short['routing']['auto_routes']['research']='changed-local-copy'
    assert shared==normal==original
    assert long==original


def test_optional_legacy_terms_remain_absent_or_null_without_an_invented_policy():
    feed={'capabilities':[{'id':'legacy-absent'},{'id':'legacy-null','retention_days':None}]}
    for workspace_days in [None,1,3650]:
        assert apply_workspace_retention(feed,workspace_days)==feed
