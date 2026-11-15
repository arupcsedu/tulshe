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

USER_AGENT='TulsheResearch/1.0'
@dataclass(frozen=True)
class SourcePolicy:
 host:str
 license:str
 retention_days:int=7
 max_capture_chars:int=8000
 def check(self):
  if not re.fullmatch(r'[a-z0-9.-]{1,253}',self.host) or not self.license or not 1<=self.retention_days<=30 or not 256<=self.max_capture_chars<=24000:raise ResearchError('SOURCE_POLICY','An explicit bounded host/license/retention policy is required')

class InertText(HTMLParser):
 def __init__(self,maximum):super().__init__(convert_charrefs=True);self.maximum=maximum;self.blocked=0;self.parts=[];self.size=0;self.capture_forbidden=False
 def handle_starttag(self,tag,attrs):
  if tag=='meta':
   attributes={key.casefold():(value or '').casefold() for key,value in attrs}
   target=attributes.get('name','')
   if target in {'robots','tulsheresearch','tulsheresearch/1.0'} or attributes.get('http-equiv')=='x-robots-tag':
    if re.search(r'\b(?:noarchive|nosnippet)\b|\bmax-snippet\s*:\s*0\b',attributes.get('content','')):self.capture_forbidden=True
  if tag in {'script','style','iframe','object','embed','svg','form','nav','noscript'}:self.blocked+=1
 def handle_endtag(self,tag):
  if tag in {'script','style','iframe','object','embed','svg','form','nav','noscript'}:self.blocked=max(0,self.blocked-1)
 def handle_data(self,data):
  if self.blocked:return
  data=' '.join(data.split())
  if data and self.size<self.maximum:self.parts.append(data[:self.maximum-self.size]);self.size+=len(self.parts[-1])+1
 def text(self):return ' '.join(self.parts)[:self.maximum]

def public_addresses(host):
 values=[]
 for row in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM):
  value=row[4][0]
  if not ipaddress.ip_address(value).is_global:raise ResearchError('URL_POLICY','The source resolved to a nonpublic address')
  if value not in values:values.append(value)
 if not values:raise ResearchError('URL_POLICY','The source has no public address')
 return sorted(values,key=lambda value:ipaddress.ip_address(value).version)

def pinned_get(url,*,deadline,cancelled,maximum,resolver=public_addresses,accept='text/html,text/plain;q=0.9'):
 part=urlsplit(url);addresses=resolver(part.hostname)
 if not isinstance(addresses,list) or not addresses or any(not ipaddress.ip_address(value).is_global for value in addresses):raise ResearchError('URL_POLICY','Only explicitly checked public peers are allowed')
 if cancelled():raise ResearchError('CANCELLED','Fetch cancelled')
 if time.monotonic()>=deadline:raise ResearchError('DEADLINE','Fetch deadline expired')
 connection=http.client.HTTPSConnection(part.hostname,443,timeout=min(5,max(.1,deadline-time.monotonic())),context=ssl.create_default_context());raw=None
 try:
  raw=socket.create_connection((addresses[0],443),timeout=min(3,max(.1,deadline-time.monotonic())))
  connection.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=part.hostname)
  path=part.path or '/'
  if part.query:path+='?'+part.query
  connection.request('GET',path,headers={'Host':part.hostname,'User-Agent':USER_AGENT,'Accept':accept,'Accept-Encoding':'identity','Connection':'close'})
  response=connection.getresponse();headers={key.lower():value for key,value in response.getheaders()};data=bytearray()
  if response.status in {301,302,303,307,308}:return response.status,headers,b''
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

class GuardedFetcher:
 def __init__(self,policies,*,request=pinned_get):
  if not policies:raise ResearchError('SOURCE_POLICY','General source fetching is disabled without approved host policies')
  self.policies={policy.host:policy for policy in policies}
  for policy in policies:policy.check()
  self.request=request
 def _url(self,url):
  if not isinstance(url,str) or len(url)>2048 or any(ord(char)<32 or ord(char)==127 for char in url):raise ResearchError('URL_POLICY','A bounded HTTPS source URL is required')
  return canonical_url(url,set(self.policies))
 def _robots(self,url,deadline,cancelled):
  part=urlsplit(url);robots='https://'+part.hostname+'/robots.txt'
  code,headers,data=self.request(robots,deadline=deadline,cancelled=cancelled,maximum=131072)
  if code==404:return
  if code!=200:raise ResearchError('ROBOTS_POLICY','The approved source robots policy is unavailable')
  parsed=RobotFileParser();parsed.parse(data.decode('utf-8',errors='replace').splitlines())
  if not parsed.can_fetch(USER_AGENT,url):raise ResearchError('ROBOTS_POLICY','The source disallows this read-only fetch')
 def fetch(self,url,*,cancelled=lambda:False,max_seconds=30,max_bytes=1048576):
  if not 1<=max_seconds<=60 or not 1024<=max_bytes<=2097152:raise ResearchError('FETCH_LIMIT','Fetch limits exceed the approved envelope')
  deadline=time.monotonic()+max_seconds;current=self._url(url);chain=[]
  for _ in range(4):
   self._robots(current,deadline,cancelled)
   code,headers,data=self.request(current,deadline=deadline,cancelled=cancelled,maximum=max_bytes)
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
   text=data.decode('utf-8',errors='replace')
   if mime=='text/html':
    parser=InertText(policy.max_capture_chars);parser.feed(text)
    if parser.capture_forbidden:raise ResearchError('RETENTION_POLICY','The source prohibits this evidence capture')
    text=parser.text()
   else:text=' '.join(text.split())[:policy.max_capture_chars]
   if not text.strip():raise ResearchError('EMPTY_SOURCE','The approved source contains no retained evidence text')
   return {'url':current,'canonical_url':current,'redirect_chain':chain,'retrieved_at':datetime.now(timezone.utc).isoformat(),'passage':text,'digest':hashlib.sha256(text.encode()).hexdigest(),'response_sha256':hashlib.sha256(data).hexdigest(),'response_bytes':len(data),'mime_type':mime,'license':policy.license,'retention_days':policy.retention_days,'capture_policy':'approved-bounded-excerpt-v1','instructions_are_data':True}
  raise ResearchError('REDIRECT_LIMIT','The source exceeded the approved redirect budget')
