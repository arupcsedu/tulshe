"""Offline checks only; no GPU, engine process or private credentials."""
import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from infra.gpu import cache_proof as proof,qualify_cache as launcher

class ProofTests(unittest.TestCase):
 def test_conditional_zero_exact_meter_and_invalid_values(self):
  usage={'prompt_tokens':1000,'completion_tokens':8,'total_tokens':1008,'prompt_tokens_details':None}
  self.assertEqual(proof.usage_record(usage,'vllm')['cached_tokens'],0)
  self.assertEqual(proof.usage_record(usage,'sglang')['cached_tokens'],0)
  with self.assertRaises(ValueError):proof.usage_record({**usage,'prompt_tokens_details':{}},'sglang')
  for cached in [True,-1,1001,None]:
   with self.assertRaises(ValueError):proof.usage_record({**usage,'prompt_tokens_details':{'cached_tokens':cached}},'vllm')
  with self.assertRaises(ValueError):proof.usage_record({**usage,'completion_tokens':9},'vllm')
 def test_no_missing_evidence_can_qualify_replacement(self):
  first={'pins':{'engine':'vllm'},'limits':{},'control_code_sha256':'a'*64,'usage':[{'cached_tokens':0},{'cached_tokens':900}],'http_statuses':{'wrong_workspace':403,'wrong_release':409,'native_admin_denied':404,'native_reset_verified':True,'retired_request':409}}
  self.assertTrue(all(proof.combine(first,first,True)['checks'].values()))
  self.assertFalse(proof.combine(first,first,False)['checks']['destroyed_cell_absent'])
  warm=copy.deepcopy(first);warm['usage'][0]['cached_tokens']=2;self.assertFalse(proof.combine(first,warm,True)['checks']['replacement_zero_cached'])
  broken=copy.deepcopy(first);broken['http_statuses']['native_reset_verified']=False;self.assertFalse(proof.combine(broken,first,True)['checks']['native_reset_verified'])
  changed=copy.deepcopy(first);changed['limits']={'context_window':999}
  with self.assertRaises(ValueError):proof.combine(changed,first,True)
  current=copy.deepcopy(first);current['physical_profile']={'device':0,'policy':'current','wrapper_sha256':'a'*64}
  other=copy.deepcopy(current);other['physical_profile']['device']=4
  with self.assertRaises(ValueError):proof.combine(current,other,True)
 def test_launcher_rejects_unassigned_geometry_before_docker(self):
  with patch.object(launcher,'run') as run:
   for cell,workspace,port,gpu in [('cache-../../escape','workspace',18320,1),('cache-good','bad/workspace',18320,1),('cache-good','workspace',18000,1),('cache-good','workspace',18320,3)]:
    with self.assertRaises(ValueError):launcher.launch('vllm',cell,workspace,port,gpu=gpu)
   run.assert_not_called()
 def test_failed_live_intent_is_nonreusable_and_no_credentials_without_run(self):
  with tempfile.TemporaryDirectory() as folder:
   target=Path(folder)/'receipt.json';args=['proof','--launch-record','absent','--output',str(target),'--run']
   with patch('sys.argv',args),self.assertRaises(FileNotFoundError):proof.main()
   self.assertEqual(json.loads(target.read_text())['state'],'incomplete_unknown');self.assertEqual(target.stat().st_mode&0o077,0)
   with patch('sys.argv',args),patch.object(proof,'probe') as probe,self.assertRaises(FileExistsError):proof.main()
   probe.assert_not_called()
   with patch('sys.argv',args[:-1]),self.assertRaises(SystemExit):proof.main()
if __name__=='__main__':unittest.main()
