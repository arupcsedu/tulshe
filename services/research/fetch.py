"""Approved-host read-only fetcher with DNS-pinned TLS and inert extraction.

Every redirect is revalidated. The TCP peer is the address checked by policy;
TLS SNI/certificate validation and Host still use the approved hostname. This
avoids a second DNS resolution between the SSRF check and connection.
"""
from dataclasses import dataclass
from datetime import datetime,timezone
from html.parser import HTMLParser
import hashlib,http.client,ipaddress,re,socket,ssl,time
from urllib.parse import urljoin,urlsplit
from urllib.robotparser import RobotFileParser
from .engine import ResearchError,canonical_url

USER_AGENT='TulsheResearch/1.0 (+https://github.com/arupcsedu/tulshe)'
@dataclass(frozen=True)
class SourcePolicy:
 host:str
 license:str
 retention_days:int=7
 max_capture_chars:int=8000
 def check(self):
  if not re.fullmatch(r'[a-z0-9.-]{1,253}',self.host) or not self.license or not 1<=self.retention_days<=30 or not 256<=self.max_capture_chars<=24000:raise ResearchError('SOURCE_POLICY','An explicit bounded host/license/retention policy is required')

class InertText(HTMLParser):
 # Media credits, navigation and executable/interactive blocks are not editorial
 # text. Prefer all main content over any small related-card article; article
 # content is a fallback, then the bounded ordinary body.
 BLOCKED=frozenset({'script','style','iframe','object','embed','svg','form','nav','noscript','header','footer','aside','figure','figcaption','picture','video','audio'})
 def __init__(self,maximum):
  super().__init__(convert_charrefs=True);self.maximum=maximum;self.blocked=0;self.capture_forbidden=False;self.publication_candidates=[]
  self.depth={'main':0,'article':0};self.parts={key:[]for key in ('body','main','article')};self.size={key:0 for key in self.parts}
 def handle_starttag(self,tag,attrs):
  if tag=='meta':
   attributes={key.casefold():(value or '').casefold() for key,value in attrs}
   target=attributes.get('name','')
   if target in {'robots','tulsheresearch','tulsheresearch/1.0'} or attributes.get('http-equiv')=='x-robots-tag':
    if re.search(r'\b(?:noarchive|nosnippet)\b|\bmax-snippet\s*:\s*0\b',attributes.get('content','')):self.capture_forbidden=True
   original=dict(attrs);field=attributes.get('property')or attributes.get('itemprop')
   if field in {'article:published_time','datepublished'} and len(self.publication_candidates)<16:
    self.publication_candidates.append((field,original.get('content','')))
  if tag=='time':
   original=dict(attrs);attributes={key.casefold():(value or '').casefold()for key,value in attrs}
   if attributes.get('itemprop')=='datepublished'and len(self.publication_candidates)<16:
    self.publication_candidates.append(('time:datepublished',original.get('datetime','')))
  if tag in self.BLOCKED:self.blocked+=1
  if tag in self.depth:self.depth[tag]+=1
 def handle_endtag(self,tag):
  if tag in self.BLOCKED:self.blocked=max(0,self.blocked-1)
  if tag in self.depth:self.depth[tag]=max(0,self.depth[tag]-1)
 def handle_data(self,data):
  if self.blocked:return
  data=' '.join(data.split())
  if not data:return
  for key in ('body','main','article'):
   if key!='body'and not self.depth[key]:continue
   if self.size[key]<self.maximum:
    self.parts[key].append(data[:self.maximum-self.size[key]]);self.size[key]+=len(self.parts[key][-1])+1
 def text(self):
  for key in ('main','article','body'):
   value=' '.join(self.parts[key])[:self.maximum]
   if value.strip():return value
  return ''

def publication_metadata(candidates):
 """Preserve source-declared dates without claiming independent verification."""
 records=[]
 for field,value in candidates:
  if not isinstance(value,str)or not 1<=len(value)<=100 or any(ord(c)<32 for c in value):continue
  try:
   if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):
    date=datetime.strptime(value,'%Y-%m-%d').date().isoformat();records.append((field,'date',date,date))
   else:
    stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo is None:continue
    records.append((field,'timestamp',stamp.astimezone(timezone.utc).isoformat(),stamp.date().isoformat()))
  except(ValueError,OverflowError):continue
 dates={row[3]for row in records};stamps={row[2]for row in records if row[1]=='timestamp'}
 if not records:return {'method':'source-declared-html-v1','status':'unknown','qualified':False}
 if len(dates)!=1 or len(stamps)>1:return {'method':'source-declared-html-v1','status':'ambiguous','qualified':False}
 chosen=next((row for row in records if row[1]=='timestamp'),records[0])
 return {'method':'source-declared-html-v1','status':'source_declared','qualified':False,
         'field':chosen[0],'precision':chosen[1],'date':chosen[3],
         **({'published_at':chosen[2]}if chosen[1]=='timestamp'else{})}

def public_addresses(host):
 values=[]
 try:rows=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
 except OSError:raise ResearchError('SOURCE_UNAVAILABLE','The approved source address could not be resolved securely') from None
 for row in rows:
  value=row[4][0]
  if not ipaddress.ip_address(value).is_global:raise ResearchError('URL_POLICY','The source resolved to a nonpublic address')
  if value not in values:values.append(value)
 if not values:raise ResearchError('URL_POLICY','The source has no public address')
 return sorted(values,key=lambda value:ipaddress.ip_address(value).version)

def pinned_get(url,*,deadline,cancelled,maximum,resolver=public_addresses,accept='text/html,text/plain;q=0.9'):
 def check_resolution():
  if cancelled():raise ResearchError('CANCELLED','Fetch cancelled')
  if time.monotonic()>=deadline:raise ResearchError('DEADLINE','Fetch deadline expired')
 check_resolution()
 part=urlsplit(url)
 try:addresses=resolver(part.hostname)
 except ResearchError as exc:
  # Preserve policy refusals. A DNS outage which also consumed the remaining
  # time or was cancelled reports that terminal condition without another read.
  if exc.code=='SOURCE_UNAVAILABLE':check_resolution()
  raise
 except OSError:
  check_resolution()
  raise ResearchError('SOURCE_UNAVAILABLE','The approved source address could not be resolved securely') from None
 check_resolution()
 if not isinstance(addresses,list) or not addresses or any(not ipaddress.ip_address(value).is_global for value in addresses):raise ResearchError('URL_POLICY','Only explicitly checked public peers are allowed')
 connection=http.client.HTTPSConnection(part.hostname,443,timeout=min(5,max(.1,deadline-time.monotonic())),context=ssl.create_default_context());raw=None
 try:
  raw=socket.create_connection((addresses[0],443),timeout=min(3,max(.1,deadline-time.monotonic())))
  connection.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=part.hostname)
  path=part.path or '/'
  if part.query:path+='?'+part.query
  connection.request('GET',path,headers={'Host':part.hostname,'User-Agent':USER_AGENT,'Accept':accept,'Accept-Encoding':'identity','Connection':'close'})
  response=connection.getresponse();headers={key.lower():value for key,value in response.getheaders()};data=bytearray()
  if response.status in {301,302,303,307,308,429} or response.status>=400 and 'retry-after'in headers:return response.status,headers,b''
  while chunk:=response.read(16384):
   if cancelled():raise ResearchError('CANCELLED','Fetch cancelled')
   if time.monotonic()>=deadline:raise ResearchError('DEADLINE','Fetch deadline expired')
   data.extend(chunk)
   if len(data)>maximum:raise ResearchError('SOURCE_TOO_LARGE','Source exceeds its response byte bound')
  return response.status,headers,bytes(data)
 except ResearchError:raise
 except (OSError,ssl.SSLError,http.client.HTTPException):raise ResearchError('SOURCE_UNAVAILABLE','The approved source could not be fetched securely') from None
 finally:
  connection.close()
  if raw is not None:raw.close()

def _polite_interval(lines):
 """Apply only this client's group; safely parse fractional delays and rates."""
 groups=[];agents=[];rules=[]
 for original in lines:
  line=original.split('#',1)[0].strip()
  if ':'not in line:continue
  key,value=(part.strip()for part in line.split(':',1));key=key.casefold()
  if key=='user-agent':
   if rules:groups.append((agents,rules));agents=[];rules=[]
   agents.append(value.casefold())
  elif agents:rules.append((key,value))
 if agents:groups.append((agents,rules))
 identity=USER_AGENT.split('/',1)[0].casefold()
 specific=[rules for agents,rules in groups if any(agent!='*'and agent and agent in identity for agent in agents)]
 wildcard=[rules for agents,rules in groups if '*'in agents]
 chosen=[rule for group in (specific or wildcard) for rule in group];interval=0.
 for key,value in chosen:
  if key=='crawl-delay':
   if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,3})?',value)or float(value)>86400:raise ResearchError('ROBOTS_POLICY','The source crawl-delay cannot be applied safely')
   interval=max(interval,float(value))
  elif key=='request-rate':
   match=re.fullmatch(r'([0-9]{1,4})/([0-9]{1,5})',value)
   if not match or not 1<=int(match[1])<=1000 or not 1<=int(match[2])<=86400:raise ResearchError('ROBOTS_POLICY','The source request-rate cannot be applied safely')
   interval=max(interval,int(match[2])/int(match[1]))
 return interval

class GuardedFetcher:
 def __init__(self,policies,*,request=pinned_get):
  if not policies:raise ResearchError('SOURCE_POLICY','General source fetching is disabled without approved host policies')
  self.policies={policy.host:policy for policy in policies}
  for policy in policies:policy.check()
  self.request=request;self._robots_cache={};self._last_request={};self._interval={};self._blocked_hosts=set()
 def _url(self,url):
  if not isinstance(url,str) or len(url)>2048 or any(ord(char)<32 or ord(char)==127 for char in url):raise ResearchError('URL_POLICY','A bounded HTTPS source URL is required')
  return canonical_url(url,set(self.policies))
 def _get(self,url,*,deadline,cancelled,maximum):
  host=urlsplit(url).hostname
  if host in self._blocked_hosts:raise ResearchError('SOURCE_RATE_LIMIT','The source requested no further requests in this research window')
  remaining=self._interval.get(host,0)-(time.monotonic()-self._last_request.get(host,float('-inf')))
  if remaining>0:
   if time.monotonic()+remaining>=deadline:raise ResearchError('DEADLINE','The source rate policy exceeds the remaining fetch deadline')
   until=time.monotonic()+remaining
   while time.monotonic()<until:
    if cancelled():raise ResearchError('CANCELLED','Fetch cancelled while honoring the source rate policy')
    if time.monotonic()>=deadline:raise ResearchError('DEADLINE','Fetch deadline expired during source rate wait')
    time.sleep(min(.1,max(0,until-time.monotonic())))
  if cancelled():raise ResearchError('CANCELLED','Fetch cancelled')
  if time.monotonic()>=deadline:raise ResearchError('DEADLINE','Fetch deadline expired')
  try:response=self.request(url,deadline=deadline,cancelled=cancelled,maximum=maximum)
  finally:self._last_request[host]=time.monotonic()
  code,headers,data=response
  if code==429 or code>=400 and 'retry-after'in headers:
   self._blocked_hosts.add(host)
   raise ResearchError('SOURCE_RATE_LIMIT','The source requested no further requests in this research window')
  return response
 def _robots(self,url,deadline,cancelled):
  part=urlsplit(url);host=part.hostname
  if host in self._blocked_hosts:raise ResearchError('SOURCE_RATE_LIMIT','The source requested no further requests in this research window')
  if host not in self._robots_cache:
   code,headers,data=self._get('https://'+host+'/robots.txt',deadline=deadline,cancelled=cancelled,maximum=131072)
   if code==404:self._robots_cache[host]=None
   else:
    if code!=200 or headers.get('content-encoding','identity').lower()not in{'','identity'}:raise ResearchError('ROBOTS_POLICY','The approved source robots policy is unavailable')
    lines=data.decode('utf-8',errors='replace').splitlines();parsed=RobotFileParser();parsed.parse(lines)
    self._interval[host]=_polite_interval(lines)
    self._robots_cache[host]=parsed
  parsed=self._robots_cache[host]
  if parsed is not None and not parsed.can_fetch(USER_AGENT,url):raise ResearchError('ROBOTS_POLICY','The source disallows this read-only fetch')
 def fetch(self,url,*,cancelled=lambda:False,max_seconds=30,max_bytes=1048576):
  if not 1<=max_seconds<=60 or not 1024<=max_bytes<=2097152:raise ResearchError('FETCH_LIMIT','Fetch limits exceed the approved envelope')
  deadline=time.monotonic()+max_seconds;current=self._url(url);chain=[]
  for _ in range(4):
   self._robots(current,deadline,cancelled)
   code,headers,data=self._get(current,deadline=deadline,cancelled=cancelled,maximum=max_bytes)
   if code in {301,302,303,307,308}:
    location=headers.get('location')
    if not location:raise ResearchError('URL_POLICY','Redirect has no approved destination')
    chain.append(current);current=self._url(urljoin(current,location));continue
   if code!=200:raise ResearchError('SOURCE_UNAVAILABLE','The approved source did not return usable content')
   mime=headers.get('content-type','').split(';')[0].strip().lower()
   if mime not in {'text/plain','text/html'} or headers.get('content-encoding','identity').lower() not in {'','identity'}:raise ResearchError('SOURCE_FORMAT','Only uncompressed bounded text/HTML is accepted')
   robots=headers.get('x-robots-tag','').lower()
   if any(value in robots for value in ('noarchive','nosnippet','max-snippet:0','max-snippet: 0')):raise ResearchError('RETENTION_POLICY','The source prohibits this evidence capture')
   policy=self.policies[urlsplit(current).hostname]
   text=data.decode('utf-8',errors='replace');publication={'method':'source-declared-html-v1','status':'unknown','qualified':False}
   if mime=='text/html':
    parser=InertText(policy.max_capture_chars);parser.feed(text)
    if parser.capture_forbidden:raise ResearchError('RETENTION_POLICY','The source prohibits this evidence capture')
    text=parser.text();publication=publication_metadata(parser.publication_candidates)
   else:text=' '.join(text.split())[:policy.max_capture_chars]
   if not text.strip():raise ResearchError('EMPTY_SOURCE','The approved source contains no retained evidence text')
   return {'url':current,'canonical_url':current,'redirect_chain':chain,'retrieved_at':datetime.now(timezone.utc).isoformat(),'passage':text,'digest':hashlib.sha256(text.encode()).hexdigest(),'response_sha256':hashlib.sha256(data).hexdigest(),'response_bytes':len(data),'mime_type':mime,'published_at':publication.get('published_at'),'publication_metadata':publication,'license':policy.license,'retention_days':policy.retention_days,'capture_policy':'approved-bounded-excerpt-v2','extraction_method':'bounded-main-article-editorial-v2'if mime=='text/html'else'bounded-plaintext-v1','instructions_are_data':True}
  raise ResearchError('REDIRECT_LIMIT','The source exceeded the approved redirect budget')
