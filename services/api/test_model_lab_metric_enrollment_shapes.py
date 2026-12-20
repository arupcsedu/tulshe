"""Synthetic authority boundary; real parent variant logic, no DB or native."""
from datetime import timedelta
from types import SimpleNamespace
import pytest
from . import model_lab_grounded_qualification as q
from .db import now


@pytest.mark.parametrize('base_only,slot_variants,allowed',[(False,['baseline','candidate'],True),
    (False,['baseline'],False),(True,['baseline'],True),(True,['baseline','candidate'],False)])
def test_enrollment_exactly_matches_original_native_variant_cardinality(monkeypatch,base_only,slot_variants,allowed):
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace'};born=now()-timedelta(minutes=2)
    slots=[{'id':'slot-'+v,'variant':v,'sample_id':'scn09600-cam00','group_id':'scn09600','seed':42,
        'dataset_sha256':'a'*64,'prompt_sha256':'b'*64,'settings_sha256':'c'*64} for v in slot_variants]
    ledger={'id':'synthetic-prereg','created_at':born,'content':{'protocol':{'schema_version':q.PREREG,
        'expires_at':(now()+timedelta(hours=1)).isoformat(),'evaluation_manifest_sha256':'d'*64,'cases':slots}}}
    production={'parameters':{'seed':42}}
    if base_only:production['campaign_scope']={'schema_version':'ltx-scientific-pair-scope-v1','run_id':'synthetic-run',
        'attempt_id':'synthetic-attempt','campaign_pair_id':'synthetic-pair','comparison_id':'B0','sample_id':'scn09600-cam00',
        'seed':42,'matrix_digest':'e'*64,'control_kind':'base-only'}
    parent={'id':'synthetic-parent','created_at':born+timedelta(minutes=1),'config':{'production':production}}
    monkeypatch.setattr(q.core,'_find',lambda *_:row);monkeypatch.setattr(q.core,'require_current',lambda *_:None)
    monkeypatch.setattr(q,'profile_for_preregistration',lambda *_:(ledger,{},'f'*64))
    monkeypatch.setattr(q,'_canonical_parent_before_work',lambda *_:parent)
    writes=[]
    class SQL:
        def execute(self,sql,params):
            if sql.startswith('INSERT'):writes.append(params)
            return SimpleNamespace(fetchone=lambda:None)
    bindings=[{'case_id':s['id'],'experiment_id':parent['id'],'experiment_config_sha256':'9'*64} for s in slots]
    if allowed:
        q.bind_parents(SQL(),row,ledger['id'],bindings);assert len(writes)==len(slots)
    else:
        with pytest.raises(ValueError,match='ACTUAL_PARENT_NATIVE_VARIANT_CARDINALITY'):q.bind_parents(SQL(),row,ledger['id'],bindings)
        assert not writes
