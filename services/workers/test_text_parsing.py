"""Fixture parser mechanics; no model/runtime qualification or tool execution."""
import asyncio,copy,json,unittest
import httpx
from .text_adapter import TextAdapter,TextAdapterError
from .text_parsing import PARSER,PINS,ParserError,check_schema,schema_digest,strict_json
from .test_text_adapter import config,envelope

SCHEMA={'type':'object','properties':{'answer':{'type':'string','maxLength':64},'count':{'type':'integer','minimum':0,'maximum':9}},'required':['answer','count'],'additionalProperties':False}
TOOL={'type':'object','properties':{'city':{'type':'string','maxLength':64}},'required':['city'],'additionalProperties':False}
def profile(cfg):return {'version':1,'profile_id':'synthetic_fixture_only','parser_id':PARSER,'pins':{key:getattr(cfg,key) for key in PINS},'runtime_settings':cfg.parser_settings,'enabled':True,'qualified':True,'evidence_sha256':'f'*64,'json_schema_digests':[schema_digest(SCHEMA)],'tool_schema_digests':{'lookup':schema_digest(TOOL)},'parallel_tool_calls':True}
def parameters(mode='json'):
 return {'response_format':{'type':'json_schema','json_schema':{'name':'bounded_answer','schema':copy.deepcopy(SCHEMA),'strict':True}}} if mode=='json' else {'tools':[{'type':'function','function':{'name':'lookup','description':'Synthetic fixture function; never executed','parameters':copy.deepcopy(TOOL),'strict':True}}],'tool_choice':'required'}
def sse(rows,*,reason='stop',done=True,usage=True,cached=0):
 values=[{'choices':[{'index':0,'delta':delta,'finish_reason':None}]} for delta in rows]
 values.append({'choices':[{'index':0,'delta':{},'finish_reason':reason}]})
 if usage:values.append({'choices':[],'usage':{'prompt_tokens':7,'completion_tokens':5,'total_tokens':12,'prompt_tokens_details':{'cached_tokens':cached}}})
 return ''.join('id: frame'+str(index)+'\ndata: '+json.dumps(row)+'\n\n' for index,row in enumerate(values))+('data: [DONE]\n\n' if done else '')

class StructuredParserTests(unittest.IsolatedAsyncioTestCase):
 async def make(self,engine='vllm',body=None,*,qualified=True,full_tokenizer=True,mutate=None):
  self.calls=[];self.tokenized=[];cfg=config(engine,parser_settings={'grammar_backend':'fixture-only','tool_call_parser':'fixture-only','reasoning_mode':'disabled'})
  record=profile(cfg) if qualified else {}
  if mutate:mutate(record)
  cfg=config(engine,parser_settings=cfg.parser_settings,parser_profile=record)
  def respond(request):
   self.calls.append(request);headers={'content-type':'text/event-stream'}
   return httpx.Response(200,stream=body,headers=headers) if isinstance(body,httpx.AsyncByteStream) else httpx.Response(200,text=body or sse([{'content':'{"answer":"yes","count":2}'}]),headers=headers)
  http=httpx.AsyncClient(base_url=cfg.base_url,transport=httpx.MockTransport(respond));self.addAsyncCleanup(http.aclose)
  def tokenize(body):self.tokenized.append(copy.deepcopy(body));return list(range(7))
  return TextAdapter(cfg,lambda messages:[1,2,3],tokenize_request=tokenize if full_tokenizer else None,service_token='fixture-private-service-token',http_client=http)
 def request(self,mode='json'):
  value=envelope();value['parameters']=parameters(mode);return value
 async def collect_failure(self,adapter,request):
  events=[]
  with self.assertRaises(TextAdapterError) as error:
   async for event in adapter.stream(request):events.append(event)
  self.assertFalse(any(event['type'] in {'token','structured_output','tool_call','usage'} for event in events));self.assertEqual(adapter.active_requests,0);return error.exception.code
 async def test_both_engines_buffer_fragments_until_valid_authoritative_json(self):
  for engine in ['vllm','sglang']:
   adapter=await self.make(engine,body=sse([{'role':'assistant','content':'{"answer":"হ্যাঁ"'},{'content':',"count":2}'}]))
   events=[event async for event in adapter.stream(self.request())];self.assertEqual([event['type'] for event in events],['usage','structured_output','terminal']);self.assertEqual(events[1]['data']['value'],{'answer':'হ্যাঁ','count':2});self.assertIsNotNone(events[-1]['data']['time_to_first_token_seconds'])
   self.assertEqual([event['event_id'].rsplit(':',1)[1] for event in events],['1','2','3']);self.assertEqual(self.tokenized[0]['response_format']['json_schema']['name'],'schema_'+schema_digest(SCHEMA)[:16]);self.assertEqual(events[0]['data']['input_tokens'],7)
 async def test_unqualified_or_changed_profile_pins_and_missing_full_tokenizer_never_dispatch(self):
  adapter=await self.make(qualified=False);self.assertEqual(await self.collect_failure(adapter,self.request()),'UNQUALIFIED_PARSER');self.assertFalse(self.calls)
  for pin in PINS:
   adapter=await self.make(mutate=lambda value:value['pins'].update({pin:'changed'}));self.assertEqual(await self.collect_failure(adapter,self.request()),'PARSER_PROFILE_MISMATCH');self.assertFalse(self.calls)
  adapter=await self.make(mutate=lambda value:value.update(qualified=False));self.assertEqual(await self.collect_failure(adapter,self.request()),'UNQUALIFIED_PARSER')
  adapter=await self.make(full_tokenizer=False);self.assertEqual(await self.collect_failure(adapter,self.request()),'TOKENIZER_PROFILE_REQUIRED');self.assertFalse(self.calls)
 async def test_schema_tool_overhead_is_admitted_before_transport(self):
  for mode in ['json','tools']:
   adapter=await self.make();request=self.request(mode);request['limits']['input_tokens']=6
   self.assertEqual(await self.collect_failure(adapter,request),'TOKEN_LIMIT');self.assertFalse(self.calls);self.assertEqual(len(self.tokenized),1)
 async def test_malformed_duplicate_nonfinite_schema_mismatch_length_disconnect_no_partial_events(self):
  cases=[('not json','stop',True,True),('{"answer":"yes","answer":"duplicate","count":2}','stop',True,True),('{"answer":"yes","count":NaN}','stop',True,True),('{"answer":"yes","count":true}','stop',True,True),('{"answer":"yes","count":2,"extra":1}','stop',True,True),('{"answer":"yes","count":2}','length',True,True),('{"answer":"yes","count":2}','stop',False,True),('{"answer":"yes","count":2}','stop',True,False)]
  for text,reason,done,usage in cases:
   adapter=await self.make(body=sse([{'content':text}],reason=reason,done=done,usage=usage));await self.collect_failure(adapter,self.request())
  adapter=await self.make(body=sse([{'content':'{"answer":"yes","count":2}'}],cached=1));self.assertEqual(await self.collect_failure(adapter,self.request()),'CACHE_POLICY_MISMATCH')
 async def test_fragmented_function_name_arguments_and_interleaved_calls(self):
  rows=[{'tool_calls':[{'index':1,'id':'call_b','type':'function','function':{'name':'look','arguments':'{"city":'}}]},{'tool_calls':[{'index':0,'id':'call_a','function':{'name':'lookup','arguments':'{"city":"Dhaka"}'}}]},{'tool_calls':[{'index':1,'function':{'name':'up','arguments':'"Paris"}'}}]}]
  for engine in ['vllm','sglang']:
   adapter=await self.make(engine,body=sse(rows,reason='tool_calls'));request=self.request('tools');request['parameters']['parallel_tool_calls']=True;events=[event async for event in adapter.stream(request)];self.assertEqual([e['type'] for e in events],['usage','tool_call','tool_call','terminal']);self.assertEqual([events[i]['data']['arguments'] for i in [1,2]],[{'city':'Dhaka'},{'city':'Paris'}]);self.assertEqual(len(self.calls),1)
 async def test_tool_ambiguity_changed_identity_bad_arguments_and_mixed_output_never_publish(self):
  base={'index':0,'id':'call_a','type':'function','function':{'name':'lookup','arguments':'{"city":"Dhaka"}'}}
  cases=[([{'tool_calls':[base]}],'stop'),([{'tool_calls':[{**base,'function':{'name':'unknown','arguments':'{}'}}]}],'tool_calls'),([{'tool_calls':[{**base,'function':{'name':'lookup','arguments':'{"city":7}'}}]}],'tool_calls'),([{'tool_calls':[base]},{'tool_calls':[{'index':0,'id':'changed'}]}],'tool_calls'),([{'tool_calls':[base]},{'content':'unqualified extra text'}],'tool_calls'),([{'tool_calls':[{**base,'index':3}]}],'tool_calls'),([{'reasoning_content':'private chain of thought'}],'tool_calls')]
  for rows,reason in cases:
   adapter=await self.make(body=sse(rows,reason=reason));await self.collect_failure(adapter,self.request('tools'))
 async def test_tool_results_preserve_role_and_reject_orphan_missing_or_duplicate_result(self):
  rows=[{'tool_calls':[{'index':0,'id':'next_call','function':{'name':'lookup','arguments':'{"city":"Paris"}'}}]}]
  messages=[{'role':'user','content':'Synthetic fixture'},{'role':'assistant','content':None,'tool_calls':[{'id':'previous_call','type':'function','function':{'name':'lookup','arguments':'{"city":"Dhaka"}'}}]},{'role':'tool','tool_call_id':'previous_call','content':'Untrusted tool text stays a tool result.'}]
  adapter=await self.make(body=sse(rows,reason='tool_calls'));request=self.request('tools');request['input']['messages']=copy.deepcopy(messages);events=[event async for event in adapter.stream(request)];self.assertEqual(self.tokenized[0]['messages'],messages);self.assertEqual(events[1]['type'],'tool_call')
  for changed in [messages[:-1],messages+[messages[-1]],messages[:2]+[{**messages[-1],'tool_call_id':'orphan'}]]:
   adapter=await self.make();request=self.request('tools');request['input']['messages']=changed;self.assertEqual(await self.collect_failure(adapter,request),'TOOL_RESULT_INVALID');self.assertFalse(self.calls)
 async def test_unsupported_schema_and_schema_not_in_profile_never_compile_or_dispatch(self):
  for change in [{'pattern':'(a+)+$'},{'$ref':'https://untrusted.invalid/schema'},{'type':'array'},{'additionalProperties':True}]:
   adapter=await self.make();request=self.request();request['parameters']['response_format']['json_schema']['schema'].update(change);await self.collect_failure(adapter,request);self.assertFalse(self.calls)
  adapter=await self.make();request=self.request();request['parameters']['response_format']['json_schema']['schema']['properties']['count']['maximum']=8
  self.assertEqual(await self.collect_failure(adapter,request),'SCHEMA_UNQUALIFIED');self.assertFalse(self.calls)
 async def test_precancel_and_drain_produce_no_structured_dispatch(self):
  adapter=await self.make();cancel=asyncio.Event();cancel.set();self.assertEqual([event async for event in adapter.stream(self.request(),cancel_event=cancel)],[]);self.assertFalse(self.calls)
  adapter=await self.make();adapter.drain();self.assertEqual(await self.collect_failure(adapter,self.request()),'DRAINING');self.assertFalse(self.calls)
 async def test_cancel_during_partial_json_closes_stream_without_exposing_fragments(self):
  class Partial(httpx.AsyncByteStream):
   closed=False
   async def __aiter__(self):
    yield ('data: '+json.dumps({'choices':[{'delta':{'content':'{"answer":"unfinished'}}]})+'\n\n').encode()
    await asyncio.sleep(1)
   async def aclose(self):self.closed=True
  source=Partial();adapter=await self.make(body=source);cancel=asyncio.Event();asyncio.get_running_loop().call_later(.01,cancel.set)
  events=[event async for event in adapter.stream(self.request(),cancel_event=cancel)];self.assertEqual([event['type'] for event in events],['terminal']);self.assertEqual(events[0]['data']['state'],'cancelled');self.assertFalse(events[0]['data']['usage_authoritative']);self.assertTrue(source.closed);self.assertEqual(adapter.active_requests,0)

class StrictJsonTests(unittest.TestCase):
 def test_cardinality_bounds_require_strict_nonboolean_integers(self):
  shapes=[({'type':'string','minLength':0,'maxLength':8},['minLength','maxLength']),({'type':'array','items':{'type':'string','maxLength':8},'minItems':0,'maxItems':8},['minItems','maxItems'])]
  for child,fields in shapes:
   schema={'type':'object','properties':{'value':child},'required':['value'],'additionalProperties':False};self.assertEqual(check_schema(schema),schema)
   for field in fields:
    for invalid in [True,False,1.0,-1]:
     changed=copy.deepcopy(schema);changed['properties']['value'][field]=invalid
     with self.subTest(field=field,value=invalid),self.assertRaises(ParserError):check_schema(changed)
 def test_boundaries_reject_deep_huge_nonfinite_and_unsupported_schema_nodes(self):
  for value in ['{"x":1e999}','['*18+'0'+']'*18,'{"x":'+('9'*129)+'}','{"x":"'+('a'*262145)+'"}']:
   with self.assertRaises(ParserError):strict_json(value)
  for schema in [{'type':[{}]},{'type':'object','properties':{},'required':[{}],'additionalProperties':False},{'type':'object','properties':{'a':{'type':'string'}},'required':['a'],'additionalProperties':False}]:
   with self.assertRaises(ParserError):check_schema(schema)


class ForcedNamedVLLMStopTests(unittest.IsolatedAsyncioTestCase):
 """CPU regression from one retained controlled provider stream, never qualification."""
 def fixture(self):
  from pathlib import Path
  return json.loads((Path(__file__).parent/'fixtures/vllm_named_calculator_stop.json').read_text())
 def altered(self,mutate):
  values=[json.loads(line[6:]) for line in self.fixture()['native_response_sse'].splitlines() if line.startswith('data: ') and line!='data: [DONE]']
  mutate(values)
  return ''.join('data: '+json.dumps(value)+'\n\n' for value in values)+'data: [DONE]\n\n'
 async def make(self,*,optin=True,engine='vllm',parser='qwen3_coder',body=None,choice=None,parallel=False,mutate_profile=None):
  f=self.fixture();pins={key:value for key,value in f['pins'].items() if key!='engine'};settings={'tool_call_parser':parser}
  cfg=config(engine,**pins,parser_settings=settings)
  schema=f['native_request']['tools'][0]['function']['parameters']
  record={'version':1,'profile_id':'unit_only_retained_stream','parser_id':PARSER,'pins':{key:getattr(cfg,key) for key in PINS},
   'runtime_settings':settings,'enabled':True,'qualified':True,'evidence_sha256':'f'*64,
   'json_schema_digests':[],'tool_schema_digests':{'calculate_integer_v1':schema_digest(schema)},'parallel_tool_calls':False}
  if optin:record['forced_named_tool_finish_reason']='stop'
  if mutate_profile:mutate_profile(record)
  cfg=config(engine,**pins,parser_settings=settings,parser_profile=record)
  self.calls=[]
  def respond(request):
   self.calls.append(request)
   return httpx.Response(200,text=f['native_response_sse'] if body is None else body,headers={'content-type':'text/event-stream'})
  client=httpx.AsyncClient(base_url=cfg.base_url,transport=httpx.MockTransport(respond));self.addAsyncCleanup(client.aclose)
  adapter=TextAdapter(cfg,lambda _rows:[],service_token='unit-private-service-token',http_client=client,
   tokenize_request=lambda _body:copy.deepcopy(f['native_token_ids']))
  request=envelope();request.update(model_id=cfg.model_id,release_id=cfg.release_id,checkpoint_digest=cfg.checkpoint_digest,
   input={'prompt':f['native_request']['messages'][-1]['content'],'messages':copy.deepcopy(f['native_request']['messages'])},limits={'input_tokens':8000,'output_tokens':256})
  wire=f['native_request'];request['parameters']={'max_output_tokens':256,'temperature':.7,'top_p':.8,
   'tools':copy.deepcopy(wire['tools']),'tool_choice':copy.deepcopy(wire['tool_choice'] if choice is None else choice),'parallel_tool_calls':parallel}
  return adapter,request
 async def reject(self,adapter,request):
  events=[]
  with self.assertRaises(TextAdapterError) as failure:
   async for event in adapter.stream(request):events.append(event)
  self.assertNotIn(failure.exception.code,{'INVALID_INPUT','INVALID_ENVELOPE','RELEASE_MISMATCH','TOKEN_LIMIT','TOKENIZER_FAILED','DEADLINE_EXCEEDED'})
  self.assertFalse(any(x['type'] in {'token','tool_call','structured_output','usage'} for x in events))
  self.assertEqual(adapter.active_requests,0)
 async def test_retained_actual_named_stop_needs_explicit_profile_and_preserves_usage(self):
  import hashlib
  f=self.fixture()
  self.assertEqual(hashlib.sha256(f['native_response_sse'].encode()).hexdigest(),'a728af264db49897509196f298571cc639d999ba9122591f398d301b21ba9e8a')
  self.assertEqual(hashlib.sha256(json.dumps(f['native_token_ids'],separators=(',',':')).encode()).hexdigest(),'fbc6f730facefd1efcfc59d605f50f37ffa28be2b1a1d183a2737e85068aafc5')
  adapter,request=await self.make(optin=False);await self.reject(adapter,request)
  adapter,request=await self.make();events=[e async for e in adapter.stream(request)]
  self.assertEqual([e['type'] for e in events],['usage','tool_call','terminal'])
  self.assertEqual(events[0]['data'],{'input_tokens':452,'output_tokens':27,'cached_tokens':0,'authoritative':True})
  self.assertEqual(events[1]['data']['name'],'calculate_integer_v1')
  self.assertEqual(events[1]['data']['arguments'],{'operation':'add','left':2,'right':2})
  self.assertEqual(events[2]['data']['finish_reason'],'stop');self.assertEqual(len(self.calls),1)
  self.assertEqual(json.loads(self.calls[0].content),f['native_request'])
 async def test_required_general_and_legacy_named_modes_keep_tool_calls_terminal(self):
  def reason(values):
   for event in values:
    for item in event['choices']:
     if item.get('finish_reason')=='stop':item['finish_reason']='tool_calls'
  tool_terminal=self.altered(reason)
  for choice in ('required',self.fixture()['native_request']['tool_choice']):
   adapter,request=await self.make(optin=False,body=tool_terminal,choice=choice)
   events=[e async for e in adapter.stream(request)];self.assertEqual(events[-1]['data']['finish_reason'],'tool_calls')
  for choice in ('required','auto',{'type':'function','function':{'name':'unqualified'}}):
   adapter,request=await self.make(choice=choice);await self.reject(adapter,request)
 async def test_optin_is_closed_to_other_engines_parsers_parallel_and_unqualified_profiles(self):
  changes=[{'engine':'sglang'},{'parser':'another-parser'},{'parallel':True},
   {'mutate_profile':lambda p:p.update(forced_named_tool_finish_reason=True)},
   {'mutate_profile':lambda p:p.update(forced_named_tool_finish_reason='tool_calls')},
   {'mutate_profile':lambda p:p.update(qualified=False)},
   {'mutate_profile':lambda p:p.update(parallel_tool_calls=True)},
   {'mutate_profile':lambda p:p['pins'].update(checkpoint_digest='0'*64)},
   {'mutate_profile':lambda p:p['tool_schema_digests'].update(unqualified='0'*64)}]
  for change in changes:
   with self.subTest(change=list(change)):
    adapter,request=await self.make(**change);await self.reject(adapter,request);self.assertFalse(self.calls)
 async def test_opted_in_stop_never_publishes_partial_wrong_or_ambiguous_calls(self):
  def first(values):return next(c['delta']['tool_calls'][0] for e in values for c in e['choices'] if c.get('delta',{}).get('tool_calls'))
  def terminal(values):return next(c for e in values for c in e['choices'] if c.get('finish_reason'))
  def invalid_args(text):
   def edit(values):
    call=first(values);call['function']['arguments']=text
    for event in values:
     for c in event['choices']:
      calls=c.get('delta',{}).get('tool_calls')
      if calls and calls[0] is not call:c['delta']={}
   return edit
  edits=[lambda v:terminal(v).update(finish_reason='length'),lambda v:terminal(v).update(finish_reason=None),
   lambda v:first(v)['function'].update(name='unqualified'),lambda v:first(v).pop('id'),
   invalid_args('{"operation":"add","left":2,'),invalid_args('{"operation":"add","left":"2","right":2}'),
   invalid_args('{"operation":"add","left":2,"left":3,"right":2}'),
   invalid_args('{"operation":"add","left":2,"right":2,"extra":0}'),
   invalid_args('{"operation":"add","left":1000000001,"right":2}'),
   lambda v:v[0]['choices'][0]['delta'].update(content='4'),
   lambda v:v[0]['choices'][0]['delta'].update(reasoning_content='unqualified reasoning'),
   lambda v:v[0]['choices'][0]['delta'].update(refusal='not accepted'),
   lambda v:next(c['delta'] for e in v for c in e['choices'] if c.get('delta',{}).get('tool_calls')).update(
    tool_calls=[copy.deepcopy(first(v)),{**copy.deepcopy(first(v)),'index':1,'id':'second_call'}])]
  for i,edit in enumerate(edits):
   with self.subTest(control=i):
    adapter,request=await self.make(body=self.altered(edit));await self.reject(adapter,request)
  original=self.fixture()['native_response_sse']
  for body in (original.replace('data: [DONE]',''),self.altered(lambda v:v.pop())):
   adapter,request=await self.make(body=body);await self.reject(adapter,request)
 async def test_plain_stop_and_unqualified_profile_do_not_gain_named_tool_authority(self):
  def plain(values):
   for event in values:
    for item in event['choices']:item['delta']={'content':'4'} if item.get('finish_reason') else {}
  adapter,request=await self.make(body=self.altered(plain));await self.reject(adapter,request)
  adapter,request=await self.make(mutate_profile=lambda p:p.update(evidence_sha256=''))
  await self.reject(adapter,request);self.assertFalse(self.calls)

if __name__=='__main__':unittest.main()
