"""Bounded OpenAI chat JSON/tool parsing; exact operator-qualified profiles only.

This module never executes a tool, fetches a schema, exposes reasoning, or turns
fixture success into model/runtime qualification. Current serving profiles omit
the qualification record and cannot select these modes.
"""
import functools,hashlib,json,math,re

PINS=('engine','model_id','release_id','checkpoint_digest','tokenizer_digest','template_digest','image_digest','upstream_revision')
PARSER='openai-chat-delta-json-v1';MAX_OUTPUT=262144;MAX_SCHEMA=32768;NAME=r'[A-Za-z_][A-Za-z0-9_-]{0,63}';CALL_ID=r'[A-Za-z0-9_.:-]{1,128}'
class ParserError(ValueError):
 def __init__(self,code):self.code=code;super().__init__('The qualified structured-output parser rejected this request or response.')
def require(condition,code='STRUCTURED_INVALID'):
 if not condition:raise ParserError(code)
def bounded_errors(function):
 @functools.wraps(function)
 def call(*args,**kwargs):
  try:return function(*args,**kwargs)
  except ParserError:raise
  except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):raise ParserError('STRUCTURED_INVALID') from None
 return call
def packed(value):
 try:return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
 except (ValueError,TypeError,RecursionError,UnicodeError):raise ParserError('STRUCTURED_INVALID') from None
def schema_digest(value):return hashlib.sha256(packed(value)).hexdigest()
def _pairs(items):
 result={}
 for key,value in items:require(key not in result);result[key]=value
 return result
def _integer(value):require(len(value.lstrip('-'))<=128);return int(value)
def _invalid_constant(value):raise ParserError('STRUCTURED_INVALID')
@bounded_errors
def strict_json(text):
 require(isinstance(text,str) and 0<len(text.encode())<=MAX_OUTPUT)
 try:value=json.loads(text,object_pairs_hook=_pairs,parse_int=_integer,parse_constant=_invalid_constant)
 except (ValueError,UnicodeError,RecursionError):raise ParserError('STRUCTURED_INVALID') from None
 def walk(item,depth=0):
  require(depth<=16)
  if isinstance(item,float):require(math.isfinite(item))
  if isinstance(item,dict):
   for part in item.values():walk(part,depth+1)
  if isinstance(item,list):
   require(len(item)<=1024)
   for part in item:walk(part,depth+1)
 walk(value);return value
@bounded_errors
def check_schema(schema):
 require(isinstance(schema,dict) and len(packed(schema))<=MAX_SCHEMA,'SCHEMA_UNSUPPORTED');nodes=[0]
 def visit(value,depth):
  nodes[0]+=1;require(depth<=8 and nodes[0]<=256 and isinstance(value,dict),'SCHEMA_UNSUPPORTED')
  kinds=value.get('type');kinds=kinds if isinstance(kinds,list) else [kinds]
  require(kinds and all(isinstance(kind,str) and kind in {'object','array','string','integer','number','boolean','null'} for kind in kinds) and len(kinds)==len(set(kinds)) and len(kinds)<=2 and (len(kinds)==1 or 'null' in kinds),'SCHEMA_UNSUPPORTED')
  kind=next((kind for kind in kinds if kind!='null'),'null');common={'type','description','enum','const'}
  if 'description' in value:require(isinstance(value['description'],str) and len(value['description'])<=1024,'SCHEMA_UNSUPPORTED')
  if 'enum' in value:require(isinstance(value['enum'],list) and 1<=len(value['enum'])<=32 and all(item is None or type(item) in {str,int,float,bool} for item in value['enum']) and len(packed(value['enum']))<=4096,'SCHEMA_UNSUPPORTED')
  if 'const' in value:require(value['const'] is None or type(value['const']) in {str,int,float,bool},'SCHEMA_UNSUPPORTED')
  if kind=='object':
   require(not set(value)-common-{'properties','required','additionalProperties'} and isinstance(value.get('properties'),dict) and len(value['properties'])<=64 and value.get('additionalProperties') is False,'SCHEMA_UNSUPPORTED')
   names=value.get('required');require(isinstance(names,list) and len(names)==len(set(names)) and set(names)==set(value['properties']),'SCHEMA_UNSUPPORTED')
   for name,child in value['properties'].items():require(isinstance(name,str) and re.fullmatch(NAME,name),'SCHEMA_UNSUPPORTED');visit(child,depth+1)
  elif kind=='array':
   require(not set(value)-common-{'items','minItems','maxItems'} and type(value.get('minItems',0)) is int and type(value.get('maxItems')) is int and 0<=value.get('minItems',0)<=value['maxItems']<=64,'SCHEMA_UNSUPPORTED');visit(value.get('items'),depth+1)
  elif kind=='string':
   # A finite string enum is already a strict length bound. Preserve the
   # approved schema bytes instead of injecting a redundant maxLength.
   bounded_enum=value.get('enum');enum_max=max(map(len,bounded_enum)) if isinstance(bounded_enum,list) and bounded_enum and all(isinstance(part,str) for part in bounded_enum) else None
   maximum=value.get('maxLength',enum_max)
   require(not set(value)-common-{'minLength','maxLength'} and type(value.get('minLength',0)) is int and type(maximum) is int and 0<=value.get('minLength',0)<=maximum<=4096,'SCHEMA_UNSUPPORTED')
  elif kind in {'integer','number'}:
   require(not set(value)-common-{'minimum','maximum'},'SCHEMA_UNSUPPORTED')
   for key in ['minimum','maximum']:
    if key in value:require(type(value[key]) in {int,float} and math.isfinite(value[key]),'SCHEMA_UNSUPPORTED')
   if 'minimum' in value and 'maximum' in value:require(value['minimum']<=value['maximum'],'SCHEMA_UNSUPPORTED')
  else:require(not set(value)-common,'SCHEMA_UNSUPPORTED')
 visit(schema,0);require(schema.get('type')=='object','SCHEMA_UNSUPPORTED');return schema
def validate(value,schema):
 kinds=schema['type'];kinds=kinds if isinstance(kinds,list) else [kinds]
 kind='null' if value is None else 'boolean' if type(value) is bool else 'integer' if type(value) is int else 'number' if type(value) is float else 'string' if isinstance(value,str) else 'array' if isinstance(value,list) else 'object' if isinstance(value,dict) else 'invalid'
 require(kind in kinds or kind=='integer' and 'number' in kinds)
 if 'const' in schema:require(type(value) is type(schema['const']) and value==schema['const'])
 if 'enum' in schema:require(any(type(value) is type(candidate) and value==candidate for candidate in schema['enum']))
 if kind=='object':
  require(set(value)==set(schema['properties']))
  for name,part in value.items():validate(part,schema['properties'][name])
 elif kind=='array':
  require(schema.get('minItems',0)<=len(value)<=schema['maxItems'])
  for part in value:validate(part,schema['items'])
 elif kind=='string':require(schema.get('minLength',0)<=len(value)<=schema.get('maxLength',max((len(part) for part in schema.get('enum',[]) if isinstance(part,str)),default=-1)))
 elif kind in {'integer','number'}:require(math.isfinite(value) and ('minimum' not in schema or value>=schema['minimum']) and ('maximum' not in schema or value<=schema['maximum']))
 return value
@bounded_errors
def qualified(config):
 profile=config.parser_profile
 required={'version','profile_id','parser_id','pins','runtime_settings','enabled','qualified','evidence_sha256','json_schema_digests','tool_schema_digests','parallel_tool_calls'}
 require(isinstance(profile,dict) and required<=set(profile)<=required|{'forced_named_tool_finish_reason'},'UNQUALIFIED_PARSER')
 require(type(profile['version']) is int and profile['version']==1 and profile['enabled'] is True and profile['qualified'] is True and isinstance(profile['profile_id'],str) and re.fullmatch(NAME,profile['profile_id']) and profile['parser_id']==PARSER,'UNQUALIFIED_PARSER')
 require(profile['pins']=={key:getattr(config,key) for key in PINS} and profile['runtime_settings']==config.parser_settings,'PARSER_PROFILE_MISMATCH')
 require(isinstance(profile['evidence_sha256'],str) and re.fullmatch(r'[a-f0-9]{64}',profile['evidence_sha256']) and type(profile['parallel_tool_calls']) is bool,'UNQUALIFIED_PARSER')
 require(isinstance(profile['json_schema_digests'],list) and len(profile['json_schema_digests'])<=32 and isinstance(profile['tool_schema_digests'],dict) and len(profile['tool_schema_digests'])<=8,'UNQUALIFIED_PARSER')
 for value in [*profile['json_schema_digests'],*profile['tool_schema_digests'].values()]:require(isinstance(value,str) and re.fullmatch(r'[a-f0-9]{64}',value),'UNQUALIFIED_PARSER')
 for name in profile['tool_schema_digests']:require(re.fullmatch(NAME,name),'UNQUALIFIED_PARSER')
 require(len(packed(profile))<=16384 and isinstance(config.parser_settings,dict) and not set(config.parser_settings)-{'grammar_backend','tool_call_parser','reasoning_mode'} and config.parser_settings.get('reasoning_mode','disabled')=='disabled','UNQUALIFIED_PARSER')
 # A forced named vLLM/qwen3_coder grammar emits a complete tool delta
 # with terminal stop. This is an explicit, evidence-bound profile protocol,
 # not a global alias for auto/required/parallel or unqualified tool streams.
 if 'forced_named_tool_finish_reason' in profile:
  require(profile['forced_named_tool_finish_reason']=='stop' and config.engine=='vllm'
   and config.parser_settings.get('tool_call_parser')=='qwen3_coder'
   and profile['parallel_tool_calls'] is False and len(profile['tool_schema_digests'])==1,'UNQUALIFIED_PARSER')
 return profile

class StructuredSession:
 @bounded_errors
 def __init__(self,config,parameters,*,history_tools=None):
  self.profile=qualified(config);self.mode=None;self.schema=None;self.tools={};self.calls={};self.text='';self.choice=None;self.parallel=False
  response=parameters.get('response_format');tools=parameters.get('tools')
  require(not (response is not None and tools is not None),'UNSUPPORTED_OPTION')
  if response is not None:
   require(isinstance(response,dict) and set(response)=={'type','json_schema'} and response['type']=='json_schema','SCHEMA_UNSUPPORTED');value=response['json_schema']
   require(isinstance(value,dict) and set(value)=={'name','schema','strict'} and re.fullmatch(NAME,str(value['name'])) and value['strict'] is True,'SCHEMA_UNSUPPORTED')
   self.schema=check_schema(value['schema']);fingerprint=schema_digest(self.schema);require(fingerprint in self.profile['json_schema_digests'],'SCHEMA_UNQUALIFIED');self.mode='json_schema'
   # Engine grammar caches see a fixed public schema identity, never a caller's
   # per-request label or an unapproved, dynamically varying private schema.
   self.options={'response_format':{'type':'json_schema','json_schema':{'name':'schema_'+fingerprint[:16],'schema':self.schema,'strict':True}}}
  elif tools is not None:
   require(isinstance(tools,list) and 1<=len(tools)<=8,'TOOLS_UNSUPPORTED')
   for tool in tools:
    require(isinstance(tool,dict) and set(tool)=={'type','function'} and tool['type']=='function' and isinstance(tool['function'],dict),'TOOLS_UNSUPPORTED');function=tool['function']
    require(not set(function)-{'name','parameters','description','strict'} and {'name','parameters','strict'}<=set(function) and re.fullmatch(NAME,str(function['name'])) and function['strict'] is True and function['name'] not in self.tools,'TOOLS_UNSUPPORTED')
    if 'description' in function:require(isinstance(function['description'],str) and len(function['description'])<=1024,'TOOLS_UNSUPPORTED')
    schema=check_schema(function['parameters']);require(self.profile['tool_schema_digests'].get(function['name'])==schema_digest(schema),'TOOL_UNQUALIFIED');self.tools[function['name']]=schema
   self.choice=parameters.get('tool_choice','required')
   if self.choice!='required':require(isinstance(self.choice,dict) and set(self.choice)=={'type','function'} and self.choice['type']=='function' and isinstance(self.choice['function'],dict) and set(self.choice['function'])=={'name'} and self.choice['function']['name'] in self.tools,'TOOLS_UNSUPPORTED')
   self.parallel=parameters.get('parallel_tool_calls',False);require(type(self.parallel) is bool and (not self.parallel or self.profile['parallel_tool_calls']),'TOOLS_UNSUPPORTED')
   self.mode='tools';self.options={'tools':tools,'tool_choice':self.choice,'parallel_tool_calls':self.parallel}
  else:raise ParserError('UNSUPPORTED_OPTION')
  self.history_tools={}
  if history_tools is not None:
   require(self.mode=='json_schema' and isinstance(history_tools,dict) and 1<=len(history_tools)<=8,'TOOL_UNQUALIFIED')
   for name,schema in history_tools.items():
    require(re.fullmatch(NAME,name) and self.profile['tool_schema_digests'].get(name)==schema_digest(check_schema(schema)),'TOOL_UNQUALIFIED')
    self.history_tools[name]=schema
 @bounded_errors
 def messages(self,messages):
  require(isinstance(messages,list) and 1<=len(messages)<=100,'UNSUPPORTED_INPUT');pending=set();seen=set();history=self.tools if self.mode=='tools' else self.history_tools
  for message in messages:
   require(isinstance(message,dict),'UNSUPPORTED_INPUT');role=message.get('role')
   if role=='tool':
    require(history and set(message)=={'role','tool_call_id','content'} and message['tool_call_id'] in pending and isinstance(message['content'],str) and len(message['content'].encode())<=65536,'TOOL_RESULT_INVALID');pending.remove(message['tool_call_id']);continue
   require(not pending,'TOOL_RESULT_INVALID')
   if role=='assistant' and 'tool_calls' in message:
    require(history and set(message)=={'role','content','tool_calls'} and message['content'] in {None,''} and isinstance(message['tool_calls'],list) and 1<=len(message['tool_calls'])<=4,'TOOL_RESULT_INVALID')
    for call in message['tool_calls']:
     require(isinstance(call,dict) and set(call)=={'id','type','function'} and call['type']=='function' and re.fullmatch(CALL_ID,str(call['id'])) and call['id'] not in seen and isinstance(call['function'],dict) and set(call['function'])=={'name','arguments'},'TOOL_RESULT_INVALID');function=call['function'];require(function['name'] in history,'TOOL_UNQUALIFIED');validate(strict_json(function['arguments']),history[function['name']]);seen.add(call['id']);pending.add(call['id'])
   else:require(set(message)=={'role','content'} and role in {'system','user','assistant'} and isinstance(message['content'],str),'UNSUPPORTED_INPUT')
  require(not pending,'TOOL_RESULT_INVALID');return messages
 @bounded_errors
 def feed(self,delta):
  require(not set(delta)-{'role','content','tool_calls','reasoning','reasoning_content','refusal'},'UNQUALIFIED_PARSER')
  require(not delta.get('reasoning') and not delta.get('reasoning_content') and not delta.get('refusal'),'UNQUALIFIED_PARSER')
  require(delta.get('role','assistant')=='assistant','TOOL_STREAM_INVALID')
  if delta.get('content') is not None:
   require(isinstance(delta['content'],str));self.text+=delta['content'];require(len(self.text.encode())<=MAX_OUTPUT,'OUTPUT_LIMIT')
  fragments=delta.get('tool_calls')
  if fragments:
   require(self.mode=='tools' and not self.text.strip() and isinstance(fragments,list) and len(fragments)<=4,'TOOL_STREAM_INVALID')
   for fragment in fragments:
    require(isinstance(fragment,dict) and not set(fragment)-{'index','id','type','function'} and type(fragment.get('index')) is int and 0<=fragment['index']<(4 if self.parallel else 1),'TOOL_STREAM_INVALID');index=fragment['index'];call=self.calls.setdefault(index,{'id':None,'name':'','arguments':''})
    if fragment.get('id') is not None:require(re.fullmatch(CALL_ID,str(fragment['id'])) and call['id'] in {None,fragment['id']},'TOOL_STREAM_INVALID');call['id']=fragment['id']
    require(fragment.get('type','function')=='function','TOOL_STREAM_INVALID');function=fragment.get('function',{});require(isinstance(function,dict) and not set(function)-{'name','arguments'},'TOOL_STREAM_INVALID')
    for key in ['name','arguments']:
     if key in function:require(isinstance(function[key],str),'TOOL_STREAM_INVALID');call[key]+=function[key]
    require(len(call['name'])<=64 and len(call['arguments'].encode())<=65536,'OUTPUT_LIMIT')
   require(sum(len(call['arguments'].encode()) for call in self.calls.values())+len(self.text.encode())<=MAX_OUTPUT,'OUTPUT_LIMIT')
 @bounded_errors
 def finish(self,reason):
  if self.mode=='json_schema':
   require(reason=='stop' and not self.calls,'STRUCTURED_INCOMPLETE');value=validate(strict_json(self.text),self.schema)
   return [('structured_output',{'value':value,'schema_sha256':schema_digest(self.schema),'parser_profile':self.profile['profile_id']})]
  named_stop=(reason=='stop' and self.profile.get('forced_named_tool_finish_reason')=='stop'
   and not self.parallel and len(self.tools)==1 and set(self.calls)=={0}
   and self.choice=={'type':'function','function':{'name':next(iter(self.tools))}})
  require((reason=='tool_calls' or named_stop) and self.calls and not self.text.strip(),'TOOL_STREAM_INCOMPLETE');require(set(self.calls)==set(range(len(self.calls))),'TOOL_STREAM_INVALID');seen=set();events=[]
  for index,call in sorted(self.calls.items()):
   require(call['id'] and call['id'] not in seen and call['name'] in self.tools,'TOOL_STREAM_INVALID');seen.add(call['id'])
   if self.choice!='required':require(call['name']==self.choice['function']['name'],'TOOL_STREAM_INVALID')
   value=validate(strict_json(call['arguments']),self.tools[call['name']]);events.append(('tool_call',{'index':index,'id':call['id'],'name':call['name'],'arguments':value,'schema_sha256':schema_digest(self.tools[call['name']]),'parser_profile':self.profile['profile_id']}))
  return events
