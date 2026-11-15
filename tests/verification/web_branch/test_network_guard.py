"""The synthetic supplier fixture can never fall through to a real TCP transport."""
import subprocess,sys
from pathlib import Path

def test_mock_provider_fixture_denies_both_tcp_clients_but_allows_mocks_and_unix(tmp_path):
    root=Path(__file__).resolve().parents[3]
    code='''import sys,httpx
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/'tests/verification/web_branch'))
from providers import configure
state=configure(Path(sys.argv[1]))
for kind in [httpx.HTTPTransport,httpx.AsyncHTTPTransport]:
 try:kind()
 except RuntimeError as error:assert 'forbids real TCP' in str(error)
 else:raise AssertionError('A real TCP transport was allowed')
with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'synthetic':True}))) as client:assert client.get('https://supplier.invalid').json()=={'synthetic':True}
transport=httpx.HTTPTransport(uds='/nonexistent-test-only-broker.sock');transport.close()
assert state['denied_tcp_http']==2
print('offline guard PASS')
'''
    result=subprocess.run([sys.executable,'-c',code,str(tmp_path/'providers')],cwd=root,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='offline guard PASS'
