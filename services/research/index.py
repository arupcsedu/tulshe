"""Tenant-scoped hybrid retrieval with immutable embedding/index generations."""
from dataclasses import dataclass,asdict
import hashlib,json,math,re,sqlite3,time
from .engine import ResearchError,canonical_url

def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)
def sha(value):return hashlib.sha256(packed(value).encode()).hexdigest()
def vector(value,dimensions):
 if not isinstance(value,list) or len(value)!=dimensions or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value) or not .999<=sum(x*x for x in value)<=1.001:raise ResearchError('INVALID_EMBEDDING','Index vectors must be finite normalized vectors of the pinned dimension')
 return value
def words(value):return re.findall(r'\w+',value.casefold())
@dataclass(frozen=True)
class IndexVersion:
 embedding_model_id:str
 embedding_revision:str
 embedding_digest:str
 tokenizer_digest:str
 dimensions:int=1024
 query_template:str='qwen3-instruct-query-last-token-l2-v1'
 text_transform:str='exact-utf8-no-truncate-v1'
 def checked(self):
  if not isinstance(self.dimensions,int) or isinstance(self.dimensions,bool) or not 1<=self.dimensions<=4096 or not re.fullmatch('[0-9a-f]{40}',self.embedding_revision) or any(not re.fullmatch('[0-9a-f]{64}',x) for x in (self.embedding_digest,self.tokenizer_digest)):raise ResearchError('INVALID_INDEX_VERSION','Index metadata must pin immutable model/tokenizer/dimension identities')
  return asdict(self)

class VectorIndex:
 def __init__(self,path=':memory:'):
  self.db=sqlite3.connect(path,timeout=10,check_same_thread=False);self.db.row_factory=sqlite3.Row
  self.db.executescript('CREATE TABLE IF NOT EXISTS generations(workspace TEXT NOT NULL,generation TEXT NOT NULL,version TEXT NOT NULL,created_at REAL NOT NULL,PRIMARY KEY(workspace,generation)); CREATE TABLE IF NOT EXISTS entries(workspace TEXT NOT NULL,generation TEXT NOT NULL,id TEXT NOT NULL,source_id TEXT NOT NULL,source_url TEXT NOT NULL,text TEXT NOT NULL,text_sha256 TEXT NOT NULL,vector TEXT NOT NULL,PRIMARY KEY(workspace,generation,id)); CREATE TABLE IF NOT EXISTS aliases(workspace TEXT NOT NULL,alias TEXT NOT NULL,generation TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(workspace,alias));')
 def close(self):self.db.close()
 def _scope(self,workspace,alias=None):
  if not isinstance(workspace,str) or not 1<=len(workspace)<=160 or alias is not None and not re.fullmatch('[a-zA-Z0-9_-]{1,80}',alias):raise ResearchError('INDEX_SCOPE','A trusted workspace and bounded index alias are required')
 def build(self,workspace,documents,vectors,version,*,allowed_hosts):
  self._scope(workspace);metadata=version.checked()
  if not isinstance(documents,list) or not 1<=len(documents)<=10000 or len(vectors)!=len(documents):raise ResearchError('INDEX_LIMIT','A bounded complete index generation is required')
  rows=[];seen=set()
  for doc,embedding in zip(documents,vectors):
   ident=doc.get('id');text=doc.get('text');source=doc.get('source_id');url=doc.get('source_url')
   if not isinstance(ident,str) or not 1<=len(ident)<=200 or ident in seen or not isinstance(source,str) or not 1<=len(source)<=160 or not isinstance(text,str) or not 1<=len(text.encode())<=12000 or doc.get('public') is not True or not isinstance(doc.get('license'),str) or not doc['license'] or doc.get('content_policy')!='approved-public-evidence-v1':raise ResearchError('INDEX_RIGHTS','Only deduplicated approved public evidence may enter this index profile')
   url=canonical_url(url,allowed_hosts);vector(embedding,version.dimensions);seen.add(ident)
   rows.append({'id':ident,'source_id':source,'source_url':url,'text':text,'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'vector':embedding})
  generation='index-'+sha({'workspace':workspace,'version':metadata,'entries':rows})[:32]
  with self.db:
   self.db.execute('INSERT OR IGNORE INTO generations VALUES(?,?,?,?)',(workspace,generation,packed(metadata),time.time()))
   for row in rows:self.db.execute('INSERT OR IGNORE INTO entries VALUES(?,?,?,?,?,?,?,?)',(workspace,generation,row['id'],row['source_id'],row['source_url'],row['text'],row['text_sha256'],packed(row['vector'])))
  return generation
 def activate(self,workspace,alias,generation,*,expected_generation=None):
  self._scope(workspace,alias)
  with self.db:
   self.db.execute('BEGIN IMMEDIATE')
   if not self.db.execute('SELECT 1 FROM generations WHERE workspace=? AND generation=?',(workspace,generation)).fetchone():raise ResearchError('INDEX_SCOPE','The candidate generation is unavailable in this workspace')
   old=self.db.execute('SELECT * FROM aliases WHERE workspace=? AND alias=?',(workspace,alias)).fetchone()
   if (old['generation'] if old else None)!=expected_generation:raise ResearchError('INDEX_ALIAS_CONFLICT','Refresh the current alias before activating another generation')
   revision=old['revision']+1 if old else 1
   self.db.execute('INSERT INTO aliases VALUES(?,?,?,?) ON CONFLICT(workspace,alias) DO UPDATE SET generation=excluded.generation,revision=excluded.revision',(workspace,alias,generation,revision))
  return {'generation':generation,'revision':revision}
 def query(self,workspace,alias,query_text,query_vector,version,*,limit=10):
  self._scope(workspace,alias);metadata=version.checked();vector(query_vector,version.dimensions)
  if not isinstance(query_text,str) or not query_text.strip() or len(query_text)>4096 or isinstance(limit,bool) or not isinstance(limit,int) or not 1<=limit<=20:raise ResearchError('INDEX_LIMIT','A bounded query and result limit are required')
  selected=self.db.execute('SELECT a.*,g.version FROM aliases a JOIN generations g ON g.workspace=a.workspace AND g.generation=a.generation WHERE a.workspace=? AND a.alias=?',(workspace,alias)).fetchone()
  if not selected:raise ResearchError('INDEX_SCOPE','Index is unavailable in this workspace')
  if json.loads(selected['version'])!=metadata:raise ResearchError('INDEX_VERSION_MISMATCH','This index requires its exact embedding/tokenizer version; rebuild before switching')
  rows=[dict(row) for row in self.db.execute('SELECT * FROM entries WHERE workspace=? AND generation=?',(workspace,selected['generation'])).fetchall()]
  terms=set(words(query_text));counts=[words(row['text']) for row in rows];average=sum(map(len,counts))/max(len(counts),1)
  lexical=[]
  for terms_in_doc in counts:
   score=0
   for term in terms:
    frequency=terms_in_doc.count(term);df=sum(term in other for other in counts)
    if frequency:score+=math.log(1+(len(rows)-df+.5)/(df+.5))*frequency*2.2/(frequency+1.2*(.25+.75*len(terms_in_doc)/max(average,1)))
   lexical.append(score)
  maximum=max(lexical,default=1) or 1
  results=[]
  for row,sparse in zip(rows,lexical):
   dense=json.loads(row.pop('vector'));cosine=sum(a*b for a,b in zip(query_vector,dense))
   results.append({key:value for key,value in row.items() if key!='workspace'}|{'lexical_score':sparse,'embedding_score':cosine,'hybrid_score':.5*sparse/maximum+.5*max(0,cosine),'index_version':metadata,'alias_revision':selected['revision']})
  return sorted(results,key=lambda row:(-row['hybrid_score'],row['id']))[:limit]
 def delete_source(self,workspace,source_id):
  self._scope(workspace)
  with self.db:return self.db.execute('DELETE FROM entries WHERE workspace=? AND source_id=?',(workspace,source_id)).rowcount
 def delete_workspace(self,workspace):
  self._scope(workspace)
  with self.db:
   self.db.execute('DELETE FROM entries WHERE workspace=?',(workspace,));self.db.execute('DELETE FROM aliases WHERE workspace=?',(workspace,));self.db.execute('DELETE FROM generations WHERE workspace=?',(workspace,))
