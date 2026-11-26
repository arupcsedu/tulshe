"""Private OpenAI-compatible runtime boundary shared by vLLM and SGLang.

The caller must inject the exact pinned tokenizer+chat template. No heuristic
length estimate, failover, retry, wallet mutation or public arbitrary endpoint.
"""
from __future__ import annotations
import asyncio
import hashlib
import json
import math
import re
import time
from dataclasses import dataclass,field
from contextlib import asynccontextmanager
from datetime import datetime
from typing import AsyncIterator,Callable
from urllib.parse import urlsplit
import httpx,ipaddress

def _dedicated_private_ip(host):
    try:return ipaddress.ip_address(host) in ipaddress.ip_network("172.16.0.0/12")
    except ValueError:return False

class TextAdapterError(ValueError):
    def __init__(self,code:str,message:str,*,retry_after:int|None=None):self.code=code;self.retry_after=retry_after;super().__init__(message)
@dataclass(frozen=True)
class RuntimeConfig:
    engine:str
    base_url:str
    model_id:str
    release_id:str
    checkpoint_digest:str
    tokenizer_digest:str
    template_digest:str
    image_digest:str
    upstream_revision:str
    tokenizer_base_url:str|None=None
    workspace_namespace:str|None=None
    max_input_tokens:int=8000
    max_output_tokens:int=2000
    context_window:int=10000
    reserved_context_tokens:int=0
    concurrency:int=1
    cache_mode:str="disabled"
    cache_tiers:dict=field(default_factory=dict)
    cache_profile:dict=field(default_factory=dict)
    deployment_cell_id:str|None=None
    parser_profile:dict=field(default_factory=dict)
    parser_settings:dict=field(default_factory=dict)
    fixed_json_profile:dict=field(default_factory=dict)
    fixed_json_profiles:dict=field(default_factory=dict)
    fixed_tool_profiles:dict=field(default_factory=dict)
    chat_template_kwargs:dict=field(default_factory=dict)
    health_path:str="/health"
    idle_timeout_seconds:float=30
    def __post_init__(self):
        if self.engine not in ["vllm","sglang"]:raise TextAdapterError("ENGINE_UNSUPPORTED","Unregistered text runtime")
        url=urlsplit(self.base_url)
        if url.scheme not in ["http","https"] or not url.hostname or url.username or url.password or url.path not in ["","/"] or url.query or url.fragment:raise TextAdapterError("ENDPOINT_POLICY","Runtime endpoint must be a configured private origin")
        # Operators configure a private deployment origin, never caller-supplied URLs.
        if url.scheme=="http" and url.hostname not in ["localhost","127.0.0.1","::1","vllm","sglang","runtime.test"] and not url.hostname.endswith(".internal") and not (self.cache_mode=="dedicated_workspace" and _dedicated_private_ip(url.hostname)):raise TextAdapterError("ENDPOINT_POLICY","Unencrypted runtime endpoint must be on the private service allowlist")
        for value in [self.checkpoint_digest,self.tokenizer_digest,self.template_digest]:
            if not re.fullmatch(r"[0-9a-f]{64}",value):raise TextAdapterError("UNPINNED_RELEASE","Pinned artifact digests are required")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}",self.image_digest) or not re.fullmatch(r"[0-9a-f]{40}",self.upstream_revision):raise TextAdapterError("UNPINNED_RELEASE","Immutable image and upstream revisions are required")
        if self.cache_mode=='dedicated_workspace':
            if not self.cache_profile:raise TextAdapterError('CACHE_ISOLATION','A signed exact dedicated cache profile is required')
            from .text_cache import validate_profile,CacheError
            try:validate_profile(self)
            except CacheError as error:raise TextAdapterError(error.code,'The dedicated cache profile is not qualified for this cell') from None
        elif self.cache_mode!='disabled' or self.cache_profile or not isinstance(self.cache_tiers,dict) or set(self.cache_tiers)-{'prefix','radix','host','storage','public_prefix'} or any(value!='disabled' for value in self.cache_tiers.values()):raise TextAdapterError("CACHE_ISOLATION","Unqualified cache and offload tiers must remain disabled")
        if type(self.reserved_context_tokens) is not int or not 0<=self.reserved_context_tokens<self.context_window:raise TextAdapterError("INVALID_LIMITS","Engine context overhead must be a bounded nonnegative integer")
        if self.max_input_tokens<1 or self.max_output_tokens<1 or self.context_window<1 or self.concurrency<1:raise TextAdapterError("INVALID_LIMITS","Positive runtime limits are required")

class TextAdapter:
    def __init__(self,config:RuntimeConfig,tokenize_chat:Callable[[list[dict]],list[int]],*,service_token:str,http_client:httpx.AsyncClient|None=None,clock:Callable[[],float]=time.time,tokenize_request:Callable[[dict],list[int]]|None=None,cache_store=None,stream_read_timeout_seconds:float=60):
        if not service_token or len(service_token)>4096:raise TextAdapterError("SERVICE_AUTH","Private runtime authentication is required")
        self.config=config;self.tokenize_chat=tokenize_chat;self.tokenize_request=tokenize_request;self.service_token=service_token;self.clock=clock
        self.http=http_client or httpx.AsyncClient(base_url=config.base_url,timeout=30,follow_redirects=False,trust_env=False)
        self._owns_http=http_client is None;self._active=0;self._draining=False;self._attempts=set()
        if type(stream_read_timeout_seconds)not in(int,float)or not math.isfinite(stream_read_timeout_seconds)or not 0<stream_read_timeout_seconds<=180:raise TextAdapterError("INVALID_LIMITS","A bounded private read timeout is required")
        self.stream_read_timeout_seconds=stream_read_timeout_seconds
        self.cache_store=cache_store
        if config.cache_mode=='dedicated_workspace' and cache_store is None:
            from .text_cache import configured
            self.cache_store=configured()
    async def close(self):
        if self._owns_http:await self.http.aclose()
    def drain(self):self._draining=True
    @property
    def active_requests(self):return self._active
    async def readiness(self):
        if self._draining:return {"ready":False,"reason":"draining","engine":self.config.engine,"active":self._active}
        try:
            headers={"Authorization":"Bearer "+self.service_token}
            if self.config.cache_mode=='dedicated_workspace':headers.update({'X-Workspace-ID':self.config.workspace_namespace,'X-Release-ID':self.config.release_id})
            health=await self.http.get(self.config.health_path,headers=headers,timeout=5)
            models=await self.http.get("/v1/models",headers=headers,timeout=5)
            payload=models.json()
            entries=payload.get("data",[]) if isinstance(payload,dict) else []
            ready=health.status_code==200 and models.status_code==200 and isinstance(entries,list) and any(isinstance(row,dict) and row.get("id")==self.config.model_id for row in entries)
            return {"ready":ready,"engine":self.config.engine,"release_id":self.config.release_id,"active":self._active,"cache_mode":self.config.cache_mode}
        except (httpx.HTTPError,ValueError):return {"ready":False,"reason":"runtime_unavailable","engine":self.config.engine,"active":self._active}

    def _normalize(self,envelope:dict):
        required=["schema_version","request_id","attempt_id","job_id","workspace_id","model_id","release_id","checkpoint_digest","input","limits","deadline","lease_id","tenant_cache_namespace"]
        if not isinstance(envelope,dict) or any(key not in envelope for key in required):raise TextAdapterError("INVALID_ENVELOPE","Trusted worker envelope is incomplete")
        for identifier in ["request_id","attempt_id","job_id","workspace_id","lease_id","tenant_cache_namespace"]:
            if not isinstance(envelope[identifier],str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}",envelope[identifier]):raise TextAdapterError("INVALID_ENVELOPE","Opaque operation identifiers must be bounded ASCII strings")
        if envelope["schema_version"]!="1.0.0":raise TextAdapterError("SCHEMA_VERSION","Unsupported worker envelope version")
        for field_,expected in [("model_id",self.config.model_id),("release_id",self.config.release_id),("checkpoint_digest",self.config.checkpoint_digest)]:
            if envelope[field_]!=expected:raise TextAdapterError("RELEASE_MISMATCH","Request is not pinned to this runtime release")
        if self.config.workspace_namespace and envelope["workspace_id"]!=self.config.workspace_namespace:raise TextAdapterError("TENANT_DENIED","Worker cell belongs to another workspace")
        if envelope["tenant_cache_namespace"]!=envelope["workspace_id"]:raise TextAdapterError("CACHE_ISOLATION","Cache namespace must follow the trusted workspace")
        if self.config.cache_mode=='dedicated_workspace' and envelope.get('deployment_cell_id')!=self.config.deployment_cell_id:raise TextAdapterError('CACHE_CELL_MISMATCH','The request must pin its dedicated deployment cell')
        try:
            parsed_deadline=datetime.fromisoformat(envelope["deadline"].replace("Z","+00:00"))
            if parsed_deadline.tzinfo is None:raise ValueError("Timezone required")
            deadline=parsed_deadline.timestamp()
        except (ValueError,AttributeError):raise TextAdapterError("DEADLINE_INVALID","Worker deadline is invalid")
        if deadline<=self.clock():raise TextAdapterError("DEADLINE_EXCEEDED","Worker lease has expired")
        data=envelope["input"]
        if not isinstance(data,dict) or not isinstance(data.get("prompt"),str) or not data["prompt"].strip():raise TextAdapterError("INVALID_INPUT","A text prompt is required")
        if data.get("asset_ids") or envelope.get("input_asset_refs"):raise TextAdapterError("UNSUPPORTED_INPUT","This text-only runtime has no qualified attachment parser")
        if set(data)-{"prompt","messages","asset_ids"}:raise TextAdapterError("UNSUPPORTED_INPUT","Unqualified text input field")
        parameters=envelope.get("parameters",{})
        if not isinstance(parameters,dict) or set(parameters)-{"temperature","top_p","max_output_tokens","response_format","tools","tool_choice","parallel_tool_calls"}:raise TextAdapterError("UNSUPPORTED_OPTION","Tool, reasoning and structured modes require separate exact-parser qualification")
        messages=data.get("messages",[{"role":"user","content":data["prompt"]}]);parser=None
        if set(parameters)&{'response_format','tools','tool_choice','parallel_tool_calls'}:
            from .text_parsing import StructuredSession,ParserError
            try:
                history=None
                if envelope.get('tool_profile') is not None or envelope.get('tool_stage') is not None:
                    from . import fixed_tools
                    fixed_tools.assert_tool_profile(self.config,envelope.get('tool_profile'))
                    stage=envelope.get('tool_stage')
                    if stage==fixed_tools.FINAL_STAGE:history={fixed_tools.TOOL_NAME:fixed_tools.TOOL_SCHEMA}
                    elif stage!=fixed_tools.CALL_STAGE:raise TextAdapterError('TOOL_STAGE_INVALID','Unknown fixed calculator stage')
                parser=StructuredSession(self.config,parameters,history_tools=history);messages=parser.messages(messages)
            except ParserError as error:raise TextAdapterError(error.code,'The exact structured-output profile did not admit this request') from None
        elif not isinstance(messages,list) or not messages or any(not isinstance(m,dict) or set(m)!={"role","content"} or m["role"] not in ["system","user","assistant"] or not isinstance(m["content"],str) for m in messages):raise TextAdapterError("UNSUPPORTED_INPUT","Only plain authorized text messages are supported")
        limits=envelope["limits"]
        if not isinstance(limits,dict):raise TextAdapterError("INVALID_LIMITS","Worker limits are required")
        input_cap=limits.get("input_tokens",limits.get("max_input_tokens",self.config.max_input_tokens))
        output_cap=limits.get("output_tokens",limits.get("max_output_tokens",self.config.max_output_tokens))
        requested=parameters.get("max_output_tokens",output_cap)
        for value,cap in [(input_cap,self.config.max_input_tokens),(output_cap,self.config.max_output_tokens),(requested,output_cap)]:
            if isinstance(value,bool) or not isinstance(value,int) or not 0<value<=cap:raise TextAdapterError("TOKEN_LIMIT","Requested tokens exceed the admitted profile")
        body={"model":self.config.model_id,"messages":messages,"stream":True,"stream_options":{"include_usage":True},"max_tokens":requested}
        for name,default in [("temperature",0.7),("top_p",0.8)]:
            value=parameters.get(name,default)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not (0<=value<=2 if name=="temperature" else 0<value<=1):raise TextAdapterError("UNSUPPORTED_OPTION","Sampling parameter is outside the approved range")
            body[name]=value
        if self.config.chat_template_kwargs:body["chat_template_kwargs"]=dict(self.config.chat_template_kwargs)
        if parser:
            body.update(parser.options)
            if envelope.get('tool_profile') is not None:
                fixed_tools.validate_tokenizer_request(body,self.config,envelope['tool_profile'],envelope.get('tool_stage'))
            if self.tokenize_request is None:raise TextAdapterError('TOKENIZER_PROFILE_REQUIRED','Structured profiles require exact full-request tokenization including schema and tool overhead')
        # A message-only token count cannot admit a request containing tools.
        try:prompt_tokens=self.tokenize_request(body) if parser else self.tokenize_chat(messages)
        except Exception:raise TextAdapterError("TOKENIZER_FAILED","Pinned tokenizer failed to render the request") from None
        if not isinstance(prompt_tokens,(list,tuple)) or any(isinstance(token,bool) or not isinstance(token,int) or token<0 for token in prompt_tokens):raise TextAdapterError("TOKENIZER_FAILED","Tokenizer must return actual integer token IDs")
        if len(prompt_tokens)>input_cap or len(prompt_tokens)+requested+self.config.reserved_context_tokens>self.config.context_window:raise TextAdapterError("TOKEN_LIMIT","Templated request exceeds admitted context")
        return body,deadline,len(prompt_tokens),requested,parser

    @asynccontextmanager
    async def _open_stream(self,headers,body,deadline,cancel_event,lease_valid):
        context=self.http.stream("POST","/v1/chat/completions",headers=headers,json=body,timeout=min(self.stream_read_timeout_seconds,max(0.01,deadline-self.clock())))
        opening=asyncio.create_task(context.__aenter__());entered=False
        try:
            while not opening.done():
                if cancel_event is not None and cancel_event.is_set():raise TextAdapterError("CANCELLED","Worker cancellation requested before prefill completed")
                if not lease_valid():raise TextAdapterError("LEASE_LOST","Execution lease is no longer valid")
                if self.clock()>=deadline:raise TextAdapterError("DEADLINE_EXCEEDED","Worker deadline elapsed during prefill")
                await asyncio.wait({opening},timeout=min(0.05,max(0.001,deadline-self.clock())))
            response=opening.result();entered=True
            yield response
        finally:
            if not opening.done():
                opening.cancel()
                await asyncio.gather(opening,return_exceptions=True)
            if entered:await context.__aexit__(None,None,None)

    async def stream(self,envelope:dict,*,cancel_event:asyncio.Event|None=None,lease_valid:Callable[[],bool]=lambda:True)->AsyncIterator[dict]:
        body,deadline,expected_input_tokens,output_cap,parser=self._normalize(envelope)
        if self._draining:raise TextAdapterError("DRAINING","Worker is draining")
        if self._active>=self.config.concurrency:raise TextAdapterError("BACKPRESSURE","Worker context slots are full",retry_after=1)
        attempt_id=envelope["attempt_id"]
        if attempt_id in self._attempts:raise TextAdapterError("ATTEMPT_REPLAY","An existing attempt must be resumed from control-plane events, never inferred again")
        if cancel_event is not None and cancel_event.is_set():return
        permit=None
        if self.config.cache_mode=='dedicated_workspace':
            from .text_cache import CacheError
            try:permit=self.cache_store.acquire(self.config,envelope['workspace_id'],deadline)
            except CacheError as error:raise TextAdapterError(error.code,'The dedicated cache cell was retired or changed') from None
            job_lease_valid=lease_valid;lease_valid=lambda:job_lease_valid() and permit.valid()
        self._attempts.add(attempt_id);self._active+=1;sequence=0
        def event(type_,data):
            nonlocal sequence
            sequence+=1
            return {"event_id":f"{attempt_id}:{sequence}","request_id":envelope["request_id"],"attempt_id":attempt_id,"job_id":envelope["job_id"],"type":type_,"data":data,"engine":self.config.engine,"release_id":self.config.release_id}
        headers={"Authorization":"Bearer "+self.service_token,"X-Request-ID":envelope["request_id"],"Accept":"text/event-stream"}
        if self.config.cache_mode=='dedicated_workspace':headers.update({'X-Workspace-ID':self.config.workspace_namespace,'X-Release-ID':self.config.release_id})
        started=time.monotonic();ttft=None;usage=None;finish=None;done=False;seen=set();text=""
        try:
            # Exactly one transport request. Failures never trigger a hidden retry.
            async with self._open_stream(headers,body,deadline,cancel_event,lease_valid) as response:
                if response.status_code!=200:
                    retry=response.headers.get("retry-after")
                    raise TextAdapterError("RUNTIME_BACKPRESSURE" if response.status_code==429 else "RUNTIME_ERROR","Private runtime rejected the request",retry_after=int(retry) if retry and retry.isdigit() else None)
                if "text/event-stream" not in response.headers.get("content-type",""):raise TextAdapterError("MALFORMED_STREAM","Runtime did not return SSE")
                iterator=response.aiter_lines().__aiter__();pending=None;frame=[];frame_id=None;last_data=time.monotonic()
                try:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            yield event("terminal",{"state":"cancelled","usage_authoritative":False});return
                        if not lease_valid():raise TextAdapterError("LEASE_LOST","Execution lease is no longer valid")
                        if self.clock()>=deadline:raise TextAdapterError("DEADLINE_EXCEEDED","Worker deadline elapsed")
                        if time.monotonic()-last_data>self.config.idle_timeout_seconds:raise TextAdapterError("STREAM_STALLED","Runtime stopped producing data")
                        if pending is None:pending=asyncio.create_task(anext(iterator))
                        ready,_=await asyncio.wait({pending},timeout=min(0.05,max(0.001,deadline-self.clock())))
                        if not ready:continue
                        try:line=pending.result()
                        except StopAsyncIteration:break
                        pending=None
                        if line.startswith(":"):continue
                        if len(line.encode())>1048576:raise TextAdapterError('OUTPUT_LIMIT','Runtime SSE line exceeded its bound')
                        if line.startswith("id:"):
                            frame_id=line[3:].strip()
                            if len(frame_id)>128:raise TextAdapterError('MALFORMED_STREAM','Runtime SSE identity exceeded its bound')
                            continue
                        if line.startswith("data:"):
                            frame.append(line[5:].lstrip())
                            if sum(len(part.encode()) for part in frame)>1048576:raise TextAdapterError('OUTPUT_LIMIT','Runtime SSE frame exceeded its bound')
                            continue
                        if line!="" or not frame:continue
                        payload="\n".join(frame);frame=[];last_data=time.monotonic()
                        if frame_id and frame_id in seen:frame_id=None;continue
                        if frame_id:
                            if len(seen)>=65536:raise TextAdapterError('OUTPUT_LIMIT','Runtime SSE event count exceeded its bound')
                            seen.add(frame_id)
                        frame_id=None
                        if payload=="[DONE]":done=True;break
                        try:chunk=json.loads(payload)
                        except ValueError:raise TextAdapterError("MALFORMED_STREAM","Runtime emitted invalid JSON") from None
                        if not isinstance(chunk,dict) or chunk.get("error"):raise TextAdapterError("RUNTIME_ERROR","Runtime emitted an error")
                        if chunk.get("model") not in [None,self.config.model_id]:raise TextAdapterError("RELEASE_MISMATCH","Runtime returned a different model")
                        choices=chunk.get("choices",[])
                        if not isinstance(choices,list) or len(choices)>1:raise TextAdapterError("MALFORMED_STREAM","Exactly one completion choice is supported")
                        for choice in choices:
                            if not isinstance(choice,dict):raise TextAdapterError("MALFORMED_STREAM","Completion choice must be an object")
                            delta=choice.get("delta",{})
                            if not isinstance(delta,dict):raise TextAdapterError("MALFORMED_STREAM","Completion delta must be an object")
                            if finish is not None and (any(value not in (None,'',[],{}) for value in delta.values()) or choice.get('finish_reason') is not None):raise TextAdapterError('MALFORMED_STREAM','Runtime emitted completion data after its final choice')
                            if parser:
                                from .text_parsing import ParserError
                                if ttft is None and (delta.get('content') or delta.get('tool_calls')):ttft=time.monotonic()-started
                                try:parser.feed(delta)
                                except ParserError as error:raise TextAdapterError(error.code,'Structured runtime output failed bounded parsing') from None
                            elif delta.get("tool_calls") or delta.get("reasoning_content") or delta.get("reasoning"):raise TextAdapterError("UNQUALIFIED_PARSER","Runtime emitted an unqualified tool or reasoning format")
                            content=delta.get("content") if parser is None else None
                            if content is not None:
                                if not isinstance(content,str):raise TextAdapterError("MALFORMED_STREAM","Token content must be text")
                                if content:
                                    if ttft is None:ttft=time.monotonic()-started
                                    text+=content
                                    if len(text)>1048576:raise TextAdapterError("OUTPUT_LIMIT","Runtime output exceeds the bounded text buffer")
                                    yield event("token",{"text":content})
                            if choice.get("finish_reason") is not None:
                                allowed=['stop','length','tool_calls'] if parser and parser.mode=='tools' else ['stop','length']
                                if choice["finish_reason"] not in allowed:raise TextAdapterError("FINISH_REASON","Unsupported runtime finish reason")
                                finish=choice["finish_reason"]
                        if chunk.get("usage") is not None:
                            observed=chunk["usage"]
                            if not isinstance(observed,dict):raise TextAdapterError("INVALID_USAGE","Usage must be an object")
                            inp=observed.get("prompt_tokens");out=observed.get("completion_tokens");total=observed.get("total_tokens")
                            for value in [inp,out,total]:
                                if isinstance(value,bool) or not isinstance(value,int) or value<0:raise TextAdapterError("INVALID_USAGE","Runtime usage must be measured nonnegative integers")
                            if inp!=expected_input_tokens or out>output_cap or total!=inp+out:raise TextAdapterError("USAGE_MISMATCH","Runtime token usage differs from the admitted tokenizer envelope")
                            details=observed.get("prompt_tokens_details")
                            if details is None:details={'cached_tokens':0} if self.config.cache_mode=='dedicated_workspace' and self.config.cache_profile['manifest']['usage_meter'] in {'vllm-conditional-details-v1','sglang-conditional-details-v1'} else {}
                            if not isinstance(details,dict):raise TextAdapterError("INVALID_USAGE","Token usage details must be an object")
                            cached=details.get("cached_tokens",0)
                            if isinstance(cached,bool) or not isinstance(cached,int) or not 0<=cached<=inp:raise TextAdapterError("INVALID_USAGE","Cache usage must be bounded integer tokens")
                            if cached and self.config.cache_mode=='disabled':raise TextAdapterError("CACHE_POLICY_MISMATCH","Runtime reported prefix reuse on a disabled-cache profile")
                            if self.config.cache_mode=='dedicated_workspace' and 'cached_tokens' not in details:raise TextAdapterError('CACHE_METER_MISSING','The qualified cache profile requires measured cached tokens')
                            usage={"input_tokens":inp,"output_tokens":out,"cached_tokens":cached,"authoritative":True}
                finally:
                    if pending is not None:
                        pending.cancel()
                        await asyncio.gather(pending,return_exceptions=True)
                if not done or finish is None:raise TextAdapterError("INCOMPLETE_STREAM","Runtime disconnected before an authoritative finish")
                if usage is None:raise TextAdapterError("MISSING_USAGE","Runtime did not provide authoritative usage")
                parsed=[]
                if parser:
                    from .text_parsing import ParserError
                    try:parsed=parser.finish(finish)
                    except ParserError as error:raise TextAdapterError(error.code,'Structured runtime output did not finish with a valid schema') from None
                    text=parser.text
                if cancel_event is not None and cancel_event.is_set():yield event('terminal',{'state':'cancelled','usage_authoritative':False});return
                if not lease_valid():raise TextAdapterError('LEASE_LOST','Execution lease is no longer valid')
                if self.clock()>=deadline:raise TextAdapterError('DEADLINE_EXCEEDED','Worker deadline elapsed before completion')
                yield event("usage",usage)
                for kind,value in parsed:yield event(kind,value)
                yield event("terminal",{"state":"completed","finish_reason":finish,"text":text,"time_to_first_token_seconds":ttft,"completion_seconds":time.monotonic()-started,"usage_authoritative":True})
        except TextAdapterError as error:
            if error.code=="CANCELLED":yield event("terminal",{"state":"cancelled","usage_authoritative":False})
            else:raise
        except httpx.TimeoutException:raise TextAdapterError("RUNTIME_TIMEOUT","Private runtime timed out; reconcile this attempt before retry") from None
        except httpx.HTTPError:raise TextAdapterError("RUNTIME_TRANSPORT","Private runtime disconnected; reconcile this attempt before retry") from None
        finally:
            self._active-=1
            if permit:permit.close()
