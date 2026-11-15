"""Rights and budget admission for the real upstream synthetic-only trainer."""
import copy,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from .train_ace import make_fixture,check_fixture,run
from .validation import MediaError
class ACETrainingTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name);cls.manifest=make_fixture(cls.root)
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def test_original_fixtures_have_exact_rights_and_distinct_heldout_hash(self):
  self.assertEqual(check_fixture(self.root,self.manifest),self.manifest);self.assertEqual(len({r['sha256'] for r in self.manifest['rows']}),3);self.assertEqual([r['split'] for r in self.manifest['rows']],['train','train','eval'])
 def test_rights_consent_purpose_and_production_data_are_denied(self):
  for key,value in [('license','unknown'),('synthetic',1),('consent_required',True),('purpose','user-prompts')]:
   candidate=copy.deepcopy(self.manifest);candidate['rows'][0][key]=value
   with self.assertRaises(MediaError):check_fixture(self.root,candidate)
  candidate=copy.deepcopy(self.manifest);candidate['production_data']=True
  with self.assertRaises(MediaError):check_fixture(self.root,candidate)
 def test_hash_tamper_and_train_eval_duplicate_are_denied(self):
  for change in [lambda d:d['rows'][0].update(sha256='0'*64),lambda d:d['rows'][2].update(path=d['rows'][0]['path'],sha256=d['rows'][0]['sha256']),lambda d:d['rows'][2].update(split='train')]:
   candidate=copy.deepcopy(self.manifest);change(candidate)
   with self.assertRaises(MediaError):check_fixture(self.root,candidate)
 def test_without_isolated_offline_profile_training_denies_before_model_import(self):
  with patch.dict(os.environ,{},clear=True):
   with self.assertRaises(MediaError) as caught:run(self.root,self.root/'run','sha256:'+'a'*64)
  self.assertEqual(caught.exception.code,'TRAINING_DENIED')
if __name__=='__main__':unittest.main()
