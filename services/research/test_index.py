import dataclasses,math,unittest
from .engine import ResearchError
from .index import IndexVersion,VectorIndex

class IndexTests(unittest.TestCase):
 def setUp(self):self.index=VectorIndex();self.version=IndexVersion('pinned-model','a'*40,'b'*64,'c'*64,2)
 def tearDown(self):self.index.close()
 def docs(self):return [{'id':'passage','source_id':'source','source_url':'https://en.wikipedia.org/wiki/Solar_power','text':'Solar panels convert sunlight into electricity.','public':True,'license':'CC-BY-SA-4.0','content_policy':'approved-public-evidence-v1'}]
 def build(self,workspace='a',version=None):return self.index.build(workspace,self.docs(),[[1.,0.]],version or self.version,allowed_hosts={'en.wikipedia.org'})
 def test_tenant_bound_alias_and_lookup(self):
  generation=self.build();self.index.activate('a','evidence',generation)
  result=self.index.query('a','evidence','solar',[1.,0.],self.version)
  self.assertEqual(result[0]['source_id'],'source');self.assertGreater(result[0]['hybrid_score'],0)
  for call in [lambda:self.index.activate('b','evidence',generation),lambda:self.index.query('b','evidence','solar',[1.,0.],self.version)]:
   with self.assertRaises(ResearchError):call()
 def test_version_change_needs_rebuild_and_cas_activation(self):
  a=self.build();self.index.activate('a','evidence',a)
  changed=dataclasses.replace(self.version,tokenizer_digest='d'*64)
  with self.assertRaises(ResearchError):self.index.query('a','evidence','solar',[1.,0.],changed)
  b=self.build(version=changed)
  with self.assertRaises(ResearchError):self.index.activate('a','evidence',b)
  self.index.activate('a','evidence',b,expected_generation=a)
  self.assertEqual(self.index.query('a','evidence','solar',[1.,0.],changed)[0]['alias_revision'],2)
 def test_rights_and_exact_vector_validation(self):
  for key,value in [('public',False),('license',''),('content_policy','unknown')]:
   docs=self.docs();docs[0][key]=value
   with self.assertRaises(ResearchError):self.index.build('a',docs,[[1.,0.]],self.version,allowed_hosts={'en.wikipedia.org'})
  for value in [[math.nan,0],[2,0],[True,0],[1]]:
   with self.assertRaises(ResearchError):self.index.build('a',self.docs(),[value],self.version,allowed_hosts={'en.wikipedia.org'})
 def test_delete_scope_removes_vectors_and_aliases(self):
  a=self.build();self.index.activate('a','evidence',a);b=self.build('b');self.index.activate('b','evidence',b)
  self.assertEqual(self.index.delete_source('a','source'),1)
  self.assertEqual(self.index.query('a','evidence','solar',[1.,0.],self.version),[])
  self.assertEqual(len(self.index.query('b','evidence','solar',[1.,0.],self.version)),1)
  self.index.delete_workspace('b')
  with self.assertRaises(ResearchError):self.index.query('b','evidence','solar',[1.,0.],self.version)
if __name__=='__main__':unittest.main()
