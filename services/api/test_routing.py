"""Task/difficulty policy checks; no model, payment or GPU calls."""
from copy import deepcopy
from types import SimpleNamespace
from services.research.model import PARTIAL_TERMS as MODEL_RESEARCH_PARTIAL_TERMS
from services.research.web import PARTIAL_TERMS as WEB_RESEARCH_PARTIAL_TERMS
from services.research.web_reasoning import PARTIAL_TERMS as WEB_REASONING_PARTIAL_TERMS
from services.research.frozen_reasoning import PARTIAL_TERMS as ORIGINAL_REASONING_PARTIAL_TERMS
from unittest.mock import patch
import unittest
from fastapi import HTTPException
from . import catalog, config, jobs, routing

class RoutingTests(unittest.TestCase):
    def caps(self, plan="creator"):
        return catalog.capabilities(plan)["capabilities"]
    def request(self, group="text", difficulty="standard", **extra):
        return {"capability_id":"auto","mode_group":group,"difficulty":difficulty,**extra}
    def test_catalog_publishes_server_owned_preview_and_identical_terms(self):
        for plan in ("free","creator","pro","team","enterprise"):
            payload=catalog.capabilities(plan)
            self.assertEqual(payload["price_version"],config.PRICE_VERSION)
            from services.workers.gpu_policy import profile_name
            self.assertEqual(payload['deployment_profile'],profile_name())
            self.assertEqual(len(payload["routing"]["auto_routes"]),21)
            self.assertEqual([level["id"] for level in payload["routing"]["difficulty_levels"]],["simple","standard","advanced"])
            for cap in payload["capabilities"]:
                if cap['route']=='native-conditioned-video':
                    self.assertEqual(cap['cancel_terms'],'Queued cancellation releases all credits. Running cancellation requests a stop at the native boundary; no unchecked or incomplete clip is published and unusable output releases the hold.')
                    self.assertEqual(cap['partial_terms'],'No unchecked or incomplete clip is published. Cancellation or unusable output releases the hold. P2 composition preserves the accepted original master.')
                    continue
                self.assertEqual(cap["cancel_terms"],routing.CANCEL_TERMS)
                expected_terms={
                    "native-vllm-text":routing.NATIVE_TEXT_PARTIAL_TERMS,
                    "native-sglang-text":routing.NATIVE_TEXT_PARTIAL_TERMS,
                    "native-sglang-text-64k-bf16":routing.NATIVE_TEXT_PARTIAL_TERMS+' The separate long-context execution is bounded to ten minutes; queue time is separate.',
                    "native-dedicated-text":routing.NATIVE_TEXT_PARTIAL_TERMS,
                    "native-diffusers-pair-image":'One complete accepted PNG is charged. Cancellation or source withdrawal releases the hold; no automatic inference replay.',
                    "wikipedia-qwen38-research":MODEL_RESEARCH_PARTIAL_TERMS,
                    "approved-web-readonly":WEB_RESEARCH_PARTIAL_TERMS,
                    "approved-web-qwen38-research":WEB_REASONING_PARTIAL_TERMS,
                    "original-corpus-qwen38-reasoning":ORIGINAL_REASONING_PARTIAL_TERMS,
                    "workspace-documents-readonly":'Verified matching excerpts may be delivered and charged within the quoted maximum. No usable verified excerpts means zero charge. Cancellation before publication releases the hold.',
                }
                self.assertEqual(cap["partial_terms"],expected_terms.get(cap["route"],routing.PARTIAL_TERMS))
    def test_difficulty_routes_research_and_video_to_existing_prices(self):
        for group, easy, advanced, price in [("research","research-brief","research-deep",350),("video","video-draft","video-quality",500)]:
            for level in ("simple","standard"):
                cap,_=routing.resolve(self.caps(),self.request(group,level))
                self.assertEqual(cap["id"],easy)
            cap,resolution=routing.resolve(self.caps(),self.request(group,"advanced"))
            self.assertEqual((cap["id"],cap["price_credits"]),(advanced,price))
            self.assertEqual(resolution["selection"],"auto")
    def test_single_route_tasks_disclose_difficulty_limitation(self):
        for group,task,expected in [("text","text","text-standard"),("music","song","song-standard"),("music","speech","speech-standard"),("music","effects","effects-standard")]:
            for level in ("simple","standard","advanced"):
                cap,meta=routing.resolve(self.caps(),self.request(group,level,task_type=task))
                self.assertEqual(cap["id"],expected)
                self.assertIn("difficulty does not change",meta["limitation"])
    def test_free_research_downgrade_is_disclosed_and_video_is_unavailable(self):
        cap,meta=routing.resolve(self.caps("free"),self.request("research","advanced"))
        self.assertEqual(cap["id"],"research-brief")
        self.assertIn("lower route",meta["limitation"])
        with self.assertRaises(HTTPException) as error:routing.resolve(self.caps("free"),self.request("video","advanced"))
        self.assertEqual(error.exception.status_code,403)
        preview=catalog.capabilities("free")["routing"]["auto_routes"]
        self.assertTrue(all(not row["available"] and row["capability_id"] is None for row in preview if row["mode_group"]=="video"))
    def test_external_is_never_an_automatic_fallback(self):
        caps=self.caps()
        for cap in caps:
            if not cap["external"]:cap["available"]=False
        with self.assertRaises(HTTPException):routing.resolve(caps,self.request("music"))
        self.assertFalse(any(row["available"] for row in routing.preview(caps)["auto_routes"]))
    def test_explicit_selection_stays_exact_and_legacy_request_works(self):
        for level in ("simple","standard","advanced"):
            cap,meta=routing.resolve(self.caps(),{"capability_id":"research-brief","difficulty":level})
            self.assertEqual(cap["id"],"research-brief")
            self.assertEqual(meta["selection"],"explicit")
        caps=self.caps()
        next(cap for cap in caps if cap["id"]=="research-deep")["available"]=False
        with self.assertRaises(HTTPException):routing.resolve(caps,{"capability_id":"research-deep","difficulty":"simple"})
    def test_unavailable_standard_never_upgrades_to_costlier_route(self):
        caps=self.caps()
        next(cap for cap in caps if cap["id"]=="research-brief")["available"]=False
        with self.assertRaises(HTTPException):routing.resolve(caps,self.request("research","standard"))
    def test_bad_group_task_selection_or_difficulty_is_rejected(self):
        for body in [self.request("text",task_type="song"),self.request("unknown"),self.request("text",difficulty="powerful"),self.request("text",selection="explicit"),self.request("text",selection=False),{"capability_id":"text-standard","selection":"auto"},{"capability_id":"text-standard","mode_group":"video"},self.request("music",task_type="deep_research")]:
            with self.assertRaises(HTTPException) as error:routing.resolve(self.caps(),body)
            self.assertEqual(error.exception.status_code,422)
    def test_preview_and_quote_resolution_share_policy_and_do_not_mutate_inputs(self):
        for row in catalog.capabilities("creator")["routing"]["auto_routes"]:
            if not row["available"]:continue
            body=self.request(row["mode_group"],row["difficulty"],task_type=row["task_type"])
            original=deepcopy(body)
            cap,meta=routing.resolve(self.caps(),body)
            self.assertEqual(cap["id"],row["capability_id"])
            self.assertEqual(meta["reason"],row["reason"])
            self.assertEqual(body,original)
    def test_quote_records_resolved_route_without_reservation(self):
        class Query:
            def __init__(self,value=None):self.value=value
            def fetchone(self):return self.value
        class Connection:
            def __init__(self):self.statements=[]
            def execute(self,sql,parameters):
                self.statements.append(sql)
                if sql.startswith("SELECT * FROM projects") or sql.startswith("INSERT INTO quotes"):return Query({"id":"project_fixture"})
                if sql.startswith("SELECT * FROM operations_controls"):return Query()
                raise AssertionError("Quote must not write jobs, holds, ledger or outbox")
        conn=Connection();body={**self.request("research","advanced"),"project_id":"project_fixture","input":{"prompt":"Solar power"},"parameters":{}}
        with patch.object(jobs.billing,"credits",return_value={"allowance_credits":4000}), patch("services.api.safety.check_input",return_value=SimpleNamespace(status="allow")):
            quote=jobs.quote(conn,{"id":"workspace_alpha","plan":"creator"},{"user_id":"user_alice"},body)
        self.assertEqual(quote["capability_id"],"research-deep")
        self.assertEqual(quote["max_credits"],350)
        self.assertEqual(quote["routing"]["selection"],"auto")
        self.assertEqual(quote["routing"]["difficulty"],"advanced")
        self.assertEqual(quote["cancel_terms"],catalog.capabilities("creator")["capabilities"][0]["cancel_terms"])
        self.assertEqual(len([sql for sql in conn.statements if not sql.startswith("SELECT * FROM operations_controls")]),2)

    def test_live_auto_quote_keeps_preview_destination_and_disclosed_source_terms(self):
        from services.research.registry import capabilities as live_capabilities
        rows=live_capabilities('creator',30,enabled=True)
        feed={'capabilities':rows,'routing':routing.preview(rows)}
        class Query:
            def __init__(self,value=None):self.value=value
            def fetchone(self):return self.value
        class Connection:
            def __init__(self):self.statements=[]
            def execute(self,sql,parameters):
                self.statements.append(sql)
                if sql.startswith('SELECT * FROM projects'):return Query({'id':'project_fixture'})
                if sql.startswith('SELECT * FROM operations_controls')or sql.startswith('INSERT INTO quotes'):return Query()
                raise AssertionError('Live Auto quote must not submit generation, hold credits or call sources')
        conn=Connection();body={**self.request('research','standard'),'project_id':'project_fixture','input':{'prompt':'How is sunlight converted to electricity?'},'parameters':{}}
        with patch.dict('os.environ',{'TULSHE_GPU_PROFILE':'two-a100'}),patch.object(jobs,'capabilities',return_value=feed),patch.object(jobs.billing,'credits',return_value={'allowance_credits':4000}),patch('services.api.safety.check_input',return_value=SimpleNamespace(status='allow')):
            accepted=jobs.quote(conn,{'id':'workspace_alpha','plan':'creator'},{'user_id':'user_alice'},body)
        visible=next(row for row in feed['routing']['auto_routes']if row['task_type']=='research'and row['difficulty']=='standard')
        self.assertEqual(accepted['capability_id'],visible['capability_id'])
        self.assertEqual(accepted['route'],'wikipedia-readonly')
        self.assertEqual(accepted['data_handling_terms'],rows[0]['data_handling_terms'])
        self.assertEqual(accepted['routing']['reason'],visible['reason'])
        self.assertEqual(accepted['routing']['limitation'],visible['limitation'])
        self.assertEqual(accepted['max_credits'],80)
        self.assertFalse(any('INSERT INTO jobs'in q or 'reservations'in q or 'postings'in q for q in conn.statements))
if __name__=="__main__":unittest.main()
