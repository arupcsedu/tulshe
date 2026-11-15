import asyncio
import copy
import json
import unittest
import httpx
from services.workers.text_adapter import RuntimeConfig,TextAdapterError
from services.workers.vllm import VLLMAdapter
from services.workers.sglang import SGLangAdapter

def config(engine="vllm",**kwargs):
    values=dict(engine=engine,base_url="http://runtime.test",model_id="pinned-model",release_id="release-v1",checkpoint_digest="a"*64,tokenizer_digest="b"*64,template_digest="c"*64,image_digest="sha256:"+"d"*64,upstream_revision="e"*40,chat_template_kwargs={"enable_thinking":False})
    return RuntimeConfig(**{**values,**kwargs})
def envelope():
    return {"schema_version":"1.0.0","request_id":"request1","attempt_id":"attempt1","job_id":"job1","workspace_id":"workspace_alpha","model_id":"pinned-model","release_id":"release-v1","checkpoint_digest":"a"*64,"input":{"prompt":"hello"},"limits":{"input_tokens":8,"output_tokens":16},"deadline":"2100-01-01T00:00:00Z","lease_id":"lease1","tenant_cache_namespace":"workspace_alpha"}
def chunks(*,usage=None,done=True,extra=None):
    values=[{"model":"pinned-model","choices":[{"delta":{"content":"Hello 🌍"},"finish_reason":None}]},{"choices":[{"delta":{},"finish_reason":"stop"}]}]
    if extra:values.insert(0,extra)
    if usage is not False:values.append({"choices":[],"usage":usage or {"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}})
    return "".join("data: "+json.dumps(row)+"\n\n" for row in values)+("data: [DONE]\n\n" if done else "")
class TextAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def make(self,engine="vllm",body=None,status=200,**cfg):
        self.calls=[]
        def handler(request):
            self.calls.append(request)
            if request.url.path=="/health":return httpx.Response(200)
            if request.url.path=="/v1/models":return httpx.Response(200,json={"data":[{"id":"pinned-model"}]})
            return httpx.Response(status,text=chunks() if body is None else body,headers={"content-type":"text/event-stream"})
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler),base_url="http://runtime.test")
        self.addAsyncCleanup(client.aclose)
        cls=VLLMAdapter if engine=="vllm" else SGLangAdapter
        return cls(config(engine,**cfg),lambda messages:[1,2,3],service_token="fixture-private-key",http_client=client)
    async def test_both_stream_unicode_integer_usage_and_private_headers(self):
        for engine in ["vllm","sglang"]:
            adapter=await self.make(engine)
            self.assertTrue((await adapter.readiness())["ready"])
            events=[e async for e in adapter.stream(envelope())]
            self.assertEqual([e["type"] for e in events],["token","usage","terminal"])
            self.assertEqual(events[0]["data"]["text"],"Hello 🌍")
            body=json.loads(self.calls[-1].content)
            self.assertTrue(body["stream_options"]["include_usage"])
            self.assertNotIn("workspace_id",body)
            self.assertEqual(self.calls[-1].headers["authorization"],"Bearer fixture-private-key")
    async def test_templated_limit_before_dispatch(self):
        adapter=await self.make();request=envelope();request["limits"]["input_tokens"]=2
        with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(request)]
        self.assertEqual(len(self.calls),0)
    async def test_declared_engine_guard_counts_before_dispatch(self):
        adapter=await self.make(engine="sglang",context_window=20,reserved_context_tokens=2)
        request=envelope()
        with self.assertRaises(TextAdapterError) as caught:[e async for e in adapter.stream(request)]
        self.assertEqual(caught.exception.code,"TOKEN_LIMIT");self.assertFalse(self.calls)
        request["parameters"]={"max_output_tokens":15}
        events=[e async for e in adapter.stream(request)];self.assertEqual(events[-1]["data"]["state"],"completed");self.assertEqual(len(self.calls),1)
        for invalid in [True,-1,20]:
            with self.assertRaises(TextAdapterError):config(context_window=20,reserved_context_tokens=invalid)
    async def test_replay_never_starts_second_inference(self):
        adapter=await self.make();[e async for e in adapter.stream(envelope())]
        with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(envelope())]
        self.assertEqual(len(self.calls),1)
    async def test_wrong_release_tenant_options_deadline(self):
        for key,value in [("release_id","other"),("tenant_cache_namespace","other"),("parameters",{"tools":[]}),("deadline","2020-01-01T00:00:00Z")]:
            adapter=await self.make();request=envelope();request[key]=value
            with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(request)]
            self.assertFalse(self.calls)
    async def test_usage_invalid_missing_or_overcap(self):
        for usage in [False,{"prompt_tokens":3,"completion_tokens":True,"total_tokens":4},{"prompt_tokens":3,"completion_tokens":17,"total_tokens":20},{"prompt_tokens":4,"completion_tokens":2,"total_tokens":6}]:
            adapter=await self.make(body=chunks(usage=usage))
            with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(envelope())]
            self.assertEqual(adapter.active_requests,0)
    async def test_disconnect_no_retry(self):
        adapter=await self.make(body=chunks(done=False))
        with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(envelope())]
        self.assertEqual(len(self.calls),1)
    async def test_unsupported_reasoning_and_malformed(self):
        for body in ["data: not-json\n\n",chunks(extra={"choices":[{"delta":{"tool_calls":[{}]}}]})]:
            adapter=await self.make(body=body)
            with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(envelope())]
    async def test_draining_and_precancel(self):
        adapter=await self.make();adapter.drain()
        self.assertFalse((await adapter.readiness())["ready"])
        with self.assertRaises(TextAdapterError):[e async for e in adapter.stream(envelope())]
        adapter=await self.make();cancel=asyncio.Event();cancel.set()
        self.assertEqual([e async for e in adapter.stream(envelope(),cancel_event=cancel)],[])
        self.assertFalse(self.calls)
    async def test_sse_ids_dedup(self):
        one='id: unique1\ndata: {"choices":[{"delta":{"content":"one"},"finish_reason":null}]}\n\n'
        adapter=await self.make(body=one+one+'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":1,"total_tokens":4}}\n\ndata: [DONE]\n\n')
        events=[e async for e in adapter.stream(envelope())]
        self.assertEqual(sum(e["type"]=="token" for e in events),1)
    async def test_dedicated_workspace_cache_scope(self):
        for scope in ["workspace_alpha","workspace_beta"]:
            with self.assertRaises(TextAdapterError) as error:await self.make(cache_mode="dedicated_workspace",workspace_namespace=scope)
            self.assertEqual(error.exception.code,"CACHE_ISOLATION");self.assertFalse(self.calls)
    async def test_disabled_cache_rejects_observed_reuse_before_authoritative_events(self):
        body=chunks(usage={"prompt_tokens":3,"completion_tokens":2,"total_tokens":5,"prompt_tokens_details":{"cached_tokens":1}})
        for engine in ["vllm","sglang"]:
            adapter=await self.make(engine,body=body);events=[]
            with self.assertRaises(TextAdapterError) as error:
                async for event in adapter.stream(envelope()):events.append(event)
            self.assertEqual(error.exception.code,"CACHE_POLICY_MISMATCH");self.assertFalse(any(e['type'] in {'usage','terminal'} for e in events))
    async def test_cache_offload_and_public_reuse_tiers_require_qualification(self):
        for tier in ['prefix','radix','host','storage','public_prefix']:
            with self.assertRaises(TextAdapterError):config(cache_tiers={tier:'enabled'})
if __name__=="__main__":unittest.main()
