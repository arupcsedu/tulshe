"""Fresh synthetic profile CLI tests; source0644, evidence0600, no resources."""
import importlib.util,stat
from pathlib import Path
import pytest
HERE=Path(__file__).resolve().parent
def load(name,path):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
synthetic=load('scoped_cli_synthetic_profiles',HERE/'_synthetic_profile_fixtures.py')

@pytest.mark.parametrize('kind,mode',[('autofree','captured_graph'),('runtime','eager'),('runtime','captured_graph')])
def test_new_profile_cli_reads_git0644_code_but_requires_private_evidence(tmp_path,kind,mode):
 module=load('public_scoped_'+kind+'_'+mode,HERE/('receipt_'+kind+'.py'))
 assert stat.S_IMODE((HERE/('receipt_'+kind+'.py')).stat().st_mode)==0o644
 record,expected,outcome=synthetic.autofree_fixture()if kind=='autofree'else synthetic.runtime_fixture(mode)
 outcome['receipt_sha256']=module.sha(module.packed(record));tmp_path.chmod(0o700);args=[];paths={}
 for name,value in [('receipt',record),('expected',expected),('root-run',outcome)]:
  path=tmp_path/(name+'.json');path.write_bytes(module.packed(value));path.chmod(0o600);paths[name]=path
  args+=['--'+name,str(path),'--'+name+'-sha256',module.sha(path.read_bytes())]
 output=tmp_path/'verification.json';module.main(args+['--output',str(output)])
 result=module.base.strict_json(output.read_bytes())
 assert result['passed']is True and result['full_request_kernel_time_established']is False
 assert result['frozen_v1_verifier_sha256']==module.V1_SHA and result['frozen_v2_verifier_sha256']==module.V2_SHA
 assert result['verifier_sha256']==module.sha((HERE/('receipt_'+kind+'.py')).read_bytes())
 paths['receipt'].chmod(0o644)
 with pytest.raises(module.Refused):module.main(args+['--output',str(tmp_path/'forbidden.json')])
 assert not(tmp_path/'forbidden.json').exists()
