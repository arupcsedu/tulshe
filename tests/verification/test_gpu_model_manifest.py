"""Synthetic metadata/local-file controls only; no public network requests."""
import hashlib, importlib.util, json, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'))
import gpu_model_manifest as m

def sha(data):return hashlib.sha256(data).hexdigest()
def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def put(path,value):
    raw=value if type(value) is bytes else (json.dumps(value,sort_keys=True)+'\n').encode()
    path.write_bytes(raw);path.chmod(0o600);return sha(raw)

class ModelMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.data=b'synthetic local public file only\n';self.files=[{'path':'nested/config.json','size_bytes':len(self.data),'sha256':sha(self.data),'upstream_sha256':sha(self.data),'git_blob':'a'*40}]
        self.checkpoint=sha(packed(self.files));self.repo='Example/Public';self.rev='a'*40
        self.pin={'model_id':self.repo,'upstream_revision':self.rev,'license_recorded_in_source':'Apache-2.0','checkpoint_digest':self.checkpoint,'maximum_download_bytes':1000}
        self.pins=self.root/'pins.json';put(self.pins,{'schema_version':'tulshe-public-model-pins-v1','profiles':{'synthetic':self.pin}})
        self.manifest={'model_id':self.repo,'upstream_revision':self.rev,'gated':False,'checkpoint_digest':self.checkpoint,'files':self.files}
        self.manifest_path=self.root/'public.json';mh=put(self.manifest_path,self.manifest)
        self.entry={'profile':'synthetic','model_id':self.repo,'upstream_revision':self.rev,'license':'Apache-2.0','manifest_file':'public.json','manifest_sha256':mh,'manifest_size_bytes':self.manifest_path.stat().st_size,'checkpoint_digest':self.checkpoint,'model_bytes':len(self.data),'format':'files','fetch_origin':'https://huggingface.co','relative_path':'Public/'+self.rev,'target_manifest_filename':'snapshot-manifest.json'}
        self.index={'schema_version':'tulshe-public-model-metadata-release-v1','source_revision':'b'*40,'metadata_only':True,'weights_included':False,'entries':[self.entry]}
        self.index_path=self.root/'index.json';put(self.index_path,self.index)
        self.args=SimpleNamespace(pins=str(self.pins),index=str(self.index_path),metadata_dir=str(self.root),profile='synthetic',action='plan',model_root=None)
    def refresh(self):put(self.index_path,self.index)
    def test_plan_binds_original_rows_and_revision_no_network(self):
        v=m.plan(self.args);self.assertFalse(v['network_executed']);self.assertFalse(v['access_reverified']);self.assertFalse(v['weights_verified'])
        self.assertEqual(v['files'][0]['public_url'],'https://huggingface.co/Example/Public/resolve/'+self.rev+'/nested/config.json')
        self.assertEqual(v['checkpoint_digest'],self.checkpoint)
    def test_local_verify_under_relocated_root(self):
        dest=self.root/'new-machine';(dest/'nested').mkdir(parents=True);put(dest/'nested/config.json',self.data)
        self.args.action='verify';self.args.model_root=str(dest)
        self.assertTrue(m.plan(self.args)['weights_verified'])
    def test_local_changed_bytes_fail(self):
        dest=self.root/'new-machine';(dest/'nested').mkdir(parents=True);put(dest/'nested/config.json',b'wrong')
        self.args.action='verify';self.args.model_root=str(dest)
        with self.assertRaisesRegex(m.Refused,'MODEL_LOCAL_BYTES'):m.plan(self.args)
    def test_local_symlink_not_followed(self):
        dest=self.root/'new-machine';(dest/'nested').mkdir(parents=True);foreign=self.root/'foreign';put(foreign,self.data);(dest/'nested/config.json').symlink_to(foreign)
        self.args.action='verify';self.args.model_root=str(dest)
        with self.assertRaisesRegex(m.Refused,'SYMLINK_OR_NONCANONICAL_PATH'):m.plan(self.args)
        self.assertEqual(foreign.read_bytes(),self.data)
    def test_pending_metadata_refuses(self):
        for key in ('manifest_sha256','manifest_size_bytes','checkpoint_digest','model_bytes','fetch_origin'):
            with self.subTest(key=key):
                value=json.loads(json.dumps(self.index));value['entries'][0][key]=None;put(self.index_path,value)
                with self.assertRaises(m.Refused):m.plan(self.args)
    def test_wrong_public_identity_license_and_origin_refuse(self):
        for key,value in {'model_id':'Other/Public','upstream_revision':'0'*40,'license':'Custom','checkpoint_digest':'0'*64,'fetch_origin':'https://attacker.invalid'}.items():
            with self.subTest(key=key):
                modified=json.loads(json.dumps(self.index));modified['entries'][0][key]=value;put(self.index_path,modified)
                with self.assertRaises(m.Refused):m.plan(self.args)
    def test_original_manifest_bytes_not_reformatted(self):
        self.manifest_path.write_bytes(self.manifest_path.read_bytes()+b'\n')
        with self.assertRaisesRegex(m.Refused,'METADATA_BYTE_BINDING'):m.plan(self.args)
    def test_file_list_digest_covers_original_upstream_fields(self):
        self.manifest['files'][0]['git_blob']='b'*40;mh=put(self.manifest_path,self.manifest);self.entry['manifest_sha256']=mh;self.entry['manifest_size_bytes']=self.manifest_path.stat().st_size;self.refresh()
        with self.assertRaisesRegex(m.Refused,'ORIGINAL_RECORD_DIGEST'):m.plan(self.args)
    def test_unknown_and_duplicate_profile_refuse(self):
        self.args.profile='ltx25'
        with self.assertRaisesRegex(m.Refused,'MODEL_PROFILE_NOT_APPROVED'):m.plan(self.args)
        self.args.profile='synthetic';self.index['entries'].append(dict(self.entry));self.refresh()
        with self.assertRaisesRegex(m.Refused,'MODEL_DUPLICATE_PROFILE'):m.plan(self.args)
    def test_metadata_filename_escape_and_unknown_format_refuse(self):
        for key,value in {'manifest_file':'../public.json','format':'arbitrary','relative_path':'../private','target_manifest_filename':'../bad'}.items():
            with self.subTest(key=key):
                modified=json.loads(json.dumps(self.index));modified['entries'][0][key]=value;put(self.index_path,modified)
                with self.assertRaises(m.Refused):m.plan(self.args)
    def test_private_and_gated_metadata_refuse(self):
        self.manifest['gated']=True;self.entry['manifest_sha256']=put(self.manifest_path,self.manifest);self.entry['manifest_size_bytes']=self.manifest_path.stat().st_size;self.refresh()
        with self.assertRaisesRegex(m.Refused,'SNAPSHOT_IDENTITY'):m.plan(self.args)
    def test_file_path_rules(self):
        for name in ('../private','/absolute','a/../private','a//file','a\\file','a\x00file','.',''):
            with self.subTest(name=repr(name)),self.assertRaises(m.Refused):m.safe_relative(name)
    def test_model_download_cap_and_exact_total(self):
        self.entry['model_bytes']=len(self.data)+1;self.refresh()
        with self.assertRaisesRegex(m.Refused,'MODEL_TOTAL_BYTES'):m.plan(self.args)
        self.entry['model_bytes']=len(self.data);self.refresh();self.pin['maximum_download_bytes']=1;put(self.pins,{'schema_version':'tulshe-public-model-pins-v1','profiles':{'synthetic':self.pin}})
        with self.assertRaisesRegex(m.Refused,'MODEL_DOWNLOAD_BUDGET'):m.plan(self.args)
    def test_no_network_or_model_loading_implementation(self):
        text=(ROOT/'tools/gpu_model_manifest.py').read_text()
        for token in ('urlopen','requests.get','subprocess','torch','pynvml','DockerClient'):self.assertNotIn(token,text)
    def test_verify_action_requires_explicit_model_root(self):
        self.assertEqual(m.main(['verify','--pins',str(self.pins),'--index',str(self.index_path),'--metadata-dir',str(self.root),'--profile','synthetic']),2)

if __name__=='__main__':unittest.main()
