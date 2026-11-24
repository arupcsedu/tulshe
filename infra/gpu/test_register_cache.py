import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from infra.gpu import register_cache
class RegistrationBoundaryTests(unittest.TestCase):
 def args(self,path):return ['--launch-record',str(path),'--proof','unused','--workspace-id','workspace_alpha']
 def test_no_explicit_run_reads_no_files_or_control_store(self):
  with patch.object(Path,'read_text') as read,patch.object(register_cache,'configured') as configured,self.assertRaises(SystemExit):register_cache.main(self.args(Path('missing')))
  read.assert_not_called();configured.assert_not_called()
 def test_workspace_rebinding_fails_before_store_or_network(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'record.json';path.write_text(json.dumps({'config':{'workspace_namespace':'workspace_beta'},'folder':folder}))
   with patch.object(register_cache,'configured') as configured,self.assertRaises(ValueError):register_cache.main(self.args(path)+['--run'])
   configured.assert_not_called()
 def test_invalid_ttl_fails_before_record_or_store(self):
  with patch.object(Path,'read_text') as read,patch.object(register_cache,'configured') as configured,self.assertRaises(ValueError):register_cache.main(self.args(Path('missing'))+['--run','--ttl-seconds','3601'])
  read.assert_not_called();configured.assert_not_called()
 def test_old_gpu1_or_wrong_gpu4_record_fails_before_store_and_network(self):
  for device in [1,4]:
   with tempfile.TemporaryDirectory() as folder:
    path=Path(folder)/'record.json';path.write_text(json.dumps({'config':{'workspace_namespace':'workspace_alpha'},'folder':folder,'gpu':device}))
    with patch.dict('os.environ',TULSHE_GPU_PROFILE='two-a100'),patch.object(register_cache,'configured') as configured,self.assertRaises(ValueError):register_cache.main(self.args(path)+['--run'])
    configured.assert_not_called()
if __name__=='__main__':unittest.main()
