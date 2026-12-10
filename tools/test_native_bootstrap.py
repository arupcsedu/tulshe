"""Offline fixtures only: no Docker daemon, GPU, sockets or application DB."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('native_bootstrap',Path(__file__).with_name('native_bootstrap.py'))
nb=importlib.util.module_from_spec(spec);spec.loader.exec_module(nb)
from infra.gpu import two_a100 as ctl


class Docker:
    def __init__(self):self.rows={};self.networks={};self.effects=[];self.after=None;self.lose=None
    def inspect(self,ident):
        return next((deepcopy(row)for row in self.rows.values()if ident in(row['Id'],row['Name'].lstrip('/'))),None)
    def call(self,method,path,*,body=None,missing=False):
        if method=='GET'and path.startswith('/images/'):
            return {'Id':path.split('/')[2],'Config':{'User':'65532:65532','WorkingDir':'/work','Entrypoint':['python','/opt/sandbox/worker.py'],
                    'Env':['NVIDIA_VISIBLE_DEVICES=void','CUDA_VISIBLE_DEVICES=']}}
        if method=='GET'and path.startswith('/networks/'):
            ident=path.split('/')[2]
            row=next((v for v in self.networks.values()if ident in(v['Id'],v['Name'])),None)
            if row is None and not missing:raise RuntimeError('missing fake network')
            return deepcopy(row)
        if method=='POST'and path=='/networks/create':
            name=body['Name'];ident=hashlib.sha256(name.encode()).hexdigest()
            self.networks[ident]={**deepcopy(body),'Id':ident};self.effects.append(('network',name))
            if self.after:self.after('network',name)
            if self.lose=='network':self.lose=None;raise RuntimeError('lost fake ACK')
            return {'Id':ident}
        raise AssertionError('unsupported fake Docker operation')
    def create(self,name,body):
        if self.inspect(name):raise RuntimeError('name conflict')
        ident=hashlib.sha256(name.encode()).hexdigest()
        config={k:deepcopy(v)for k,v in body.items()if k not in('HostConfig','NetworkingConfig','Image')}
        row={'Id':ident,'Name':'/'+name,'Image':body['Image'],'Config':config,'HostConfig':deepcopy(body['HostConfig']),
             'Mounts':[{'Type':'bind','Source':m['Source'],'Destination':m['Target'],'RW':not m.get('ReadOnly',False)}for m in body['HostConfig']['Mounts']],
             'State':{'Running':False}}
        self.rows[ident]=row;self.effects.append(('cell',name))
        if self.after:self.after('cell',name)
        if self.lose=='cell':self.lose=None;raise RuntimeError('lost fake ACK')
        return ident


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'clone';self.root.mkdir()
        self.weights=Path(self.tmp.name)/'weights';self.weights.mkdir();(self.weights/'tiny').mkdir()
        (self.weights/'tiny/model.bin').write_bytes(b'CPU')
        (self.root/'infra/gpu').mkdir(parents=True);(self.root/'infra/gpu/two-a100.json').write_text('{}')
        (self.root/'services').mkdir();(self.root/'services/public.py').write_text('pass\n')
        self.docker=Docker();self.observed={str(d):{'index':d,'name':'A10080GB','uuid':'GPU-'+str(d)*8+'-aaaa-bbbb-cccc-'+str(d)*12,'memory_mib':81920}for d in(0,4)}
        self.template={'schema_version':'1.0.0','profile':'two-a100','required_uid':1006,'required_gid':1006,
          'layout_sha256':nb.digest(self.root/'infra/gpu/two-a100.json'),
          'source_files':{'services/public.py':nb.digest(self.root/'services/public.py')},
          'directories':{'runtime':{'path':'.data/fresh-runtime/cell'},'cache':{'path':'.data/fresh-runtime/cache/triton'}},
          'files':{'service':{'kind':'token','path':'.data/fresh-keys/service.token'},
                   'client':{'kind':'json','path':'.data/fresh-configs/native.json','content':{'enabled':False,'token_file':'${FILE:service}','base_url':'http://127.0.0.1:18118'}}},
          'weights':{'tiny':{'relative_path':'tiny','manifest':{'files':[{'file':'model.bin','size_bytes':3,'sha256':nb.sha(b'CPU')}]}}},
          'networks':{'private':{'Driver':'bridge','Internal':True}},'cells':{},
          'runtime_environment':{'TULSHE_GPU_PROFILE':'two-a100','TULSHE_TEXT_ENABLED':'0','TULSHE_MODEL_PREPARATION_ENABLED':'0','TULSHE_TEXT_RUNTIME_FILE':'${FILE:client}'}}
        image='sha256:'+'a'*64
        for key in sorted(ctl.REBUILD_V1_CELLS):
            cell=ctl.CELLS[key]
            self.template['cells'][key]={'body':{'Image':image,'User':'1006:1006','Entrypoint':['python'],'Cmd':['-m','example'],
              'Env':[f'NVIDIA_VISIBLE_DEVICES={cell.device}','CUDA_VISIBLE_DEVICES=0','SERVICE_TOKEN=${TOKEN:service}'],
              'Labels':{},'HostConfig':{'ReadonlyRootfs':True,'Privileged':False,'CapDrop':['ALL'],'CapAdd':None,
              'PortBindings':{},'Devices':[],'AutoRemove':False,'RestartPolicy':{'Name':'no','MaximumRetryCount':0},
              'NetworkMode':'${NETWORK:private}','DeviceRequests':[{'Driver':'nvidia','Count':0,'DeviceIDs':[str(cell.device)],'Capabilities':[['gpu']],'Options':{}}],
              'Mounts':[{'Type':'bind','Source':'${DIR:runtime}','Target':'/runtime','ReadOnly':False},
                        {'Type':'bind','Source':f'${{STATE}}/devices/{cell.device}','Target':'/shared','ReadOnly':False},
                        {'Type':'bind','Source':'${WEIGHT:tiny}','Target':'/models','ReadOnly':True},
                        {'Type':'bind','Source':'${FILE:service}','Target':'/run/token','ReadOnly':True}]}}}
        self.template_file=Path(self.tmp.name)/'public.json'
        self.state=patch.object(ctl,'STATE',self.root/'.data/two-a100');self.state.start()
        self.owner=patch.object(nb.os,'getuid',return_value=1006);self.owner.start()
        self.group=patch.object(nb.os,'getgid',return_value=1006);self.group.start()
    def tearDown(self):self.group.stop();self.owner.stop();self.state.stop();self.tmp.cleanup()
    def installer(self):
        self.template_file.write_bytes(nb.packed(self.template))
        return nb.Installer(self.root,self.template_file,nb.digest(self.template_file),self.weights,self.docker,ctl,
                            observe=lambda:deepcopy(self.observed),port_check=lambda _:None)
    def prepared(self):
        installer=self.installer();installer.prepare();return installer
    def assert_refused(self,mutate):
        mutate()
        with self.assertRaises((nb.Error,OSError,ValueError)):self.installer().prepare()
        self.assertEqual(self.docker.effects,[])

    def test_all_21_stopped_cells_fresh_credentials_and_applied(self):
        installer=self.prepared();self.assertEqual(self.docker.effects,[])
        result=installer.execute();self.assertEqual(result['created_stopped_cells'],21)
        applied=nb.read_json(self.root/'.data/two-a100/applied.json',private=True)
        self.assertFalse(applied['originals_retained_stopped']);self.assertEqual(applied['model_starts'],0)
        self.assertTrue(all(not row['State']['Running']for row in self.docker.rows.values()))
        self.assertTrue(all(r['original_id'].startswith('fresh-')for r in applied['cells'].values()))
        ctl.applied(self.docker)
        before=deepcopy(self.docker.effects);self.assertEqual(installer.execute(),result);self.assertEqual(before,self.docker.effects)
        token=(self.root/'.data/fresh-keys/service.token').read_text().strip()
        self.assertGreaterEqual(len(token),48);self.assertNotIn(token,self.template_file.read_text())

    def test_existing_main_env_refused_without_reading_it(self):
        data=self.root/'.data';data.mkdir();(data/'runtime-env.json').write_text('NOT JSON DO NOT READ')
        with self.assertRaises(nb.Error):self.installer().prepare()
        self.assertEqual(self.docker.effects,[])

    def test_existing_controller_refused(self):
        (self.root/'.data/two-a100').mkdir(parents=True)
        with self.assertRaises(nb.Error):self.installer().prepare()

    def test_existing_canonical_name_refused(self):
        name=ctl.CELLS['text'].name;self.docker.rows['foreign']={'Id':'foreign','Name':'/'+name}
        with self.assertRaises(nb.Error):self.installer().prepare()
        self.assertEqual(self.docker.effects,[])

    def test_source_pin_mismatch_before_any_write(self):
        (self.root/'services/public.py').write_text('changed')
        with self.assertRaises(nb.Error):self.installer().prepare()
        self.assertFalse((self.root/'.data').exists())

    def test_changed_weights_refused_before_preparation(self):
        (self.weights/'tiny/model.bin').write_bytes(b'BAD')
        with self.assertRaises(nb.Error):self.installer().prepare()
        self.assertFalse((self.root/'.data').exists())

    def test_unlisted_weight_file_refused(self):
        (self.weights/'tiny/unlisted.py').write_text('unapproved')
        with self.assertRaises(nb.Error):self.installer().prepare()
        self.assertFalse((self.root/'.data').exists())

    def test_added_weight_file_after_prepare_prevents_create(self):
        installer=self.prepared();(self.weights/'tiny/unlisted.py').write_text('unapproved')
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(self.docker.effects,[])

    def test_21_registry_required(self):
        del self.template['cells']['wan']
        with self.assertRaises(nb.Error):self.installer().prepare()

    def test_gpu1_mapping_refused(self):
        self.template['cells']['image']['body']['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['1']
        with self.assertRaises(nb.Error):self.installer().prepare()

    def test_external_egress_and_native_enabled_refused(self):
        for mutation in ('network','env'):
            with self.subTest(mutation=mutation):
                template=deepcopy(self.template)
                if mutation=='network':self.template['networks']['private']['Internal']=False
                else:self.template['runtime_environment']['TULSHE_TEXT_ENABLED']='1'
                with self.assertRaises(nb.Error):self.installer().prepare()
                self.template=template

    def test_raw_or_writable_weight_mount_refused(self):
        for source,readonly in (('/foreign/weights',True),('${WEIGHT:tiny}',False)):
            mount=self.template['cells']['text']['body']['HostConfig']['Mounts'][2]
            mount.update(Source=source,ReadOnly=readonly)
            with self.assertRaises(nb.Error):self.installer().prepare()

    def test_source_changes_after_prepare_prevent_create(self):
        installer=self.prepared();(self.root/'services/public.py').write_text('changed')
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(self.docker.effects,[])

    def test_token_change_after_prepare_prevents_create(self):
        installer=self.prepared();(self.root/'.data/fresh-keys/service.token').write_text('changed')
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(self.docker.effects,[])

    def test_plan_change_after_prepare_prevents_create(self):
        installer=self.prepared();path=self.root/nb.STORE/'plan.json';value=nb.read_json(path,private=True)
        value['cells']['text']['HostConfig']['Privileged']=True;path.write_bytes(nb.packed(value))
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(self.docker.effects,[])

    def test_physical_uuid_change_prevents_create(self):
        installer=self.prepared();self.observed['4']['uuid']='GPU-'+'a'*36
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(self.docker.effects,[])

    def test_custody_change_after_external_create_is_not_published(self):
        installer=self.prepared()
        self.docker.after=lambda kind,name:(self.root/'.data/fresh-keys/service.token').write_text('changed')
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(len(self.docker.effects),1)
        self.assertFalse((self.root/'.data/two-a100/applied.json').exists())

    def test_lost_network_ack_observes_original_then_continues_no_replay(self):
        installer=self.prepared();self.docker.lose='network'
        with self.assertRaises(RuntimeError):installer.execute()
        installer.execute()
        self.assertEqual(sum(kind=='network'for kind,name in self.docker.effects),1)
        self.assertEqual(sum(kind=='cell'for kind,name in self.docker.effects),21)

    def test_lost_cell_ack_observes_original_then_continues_no_replay(self):
        installer=self.prepared();self.docker.lose='cell'
        with self.assertRaises(RuntimeError):installer.execute()
        installer.execute();self.assertEqual(sum(kind=='cell'for kind,name in self.docker.effects),21)

    def test_unknown_ack_missing_resource_never_retries(self):
        installer=self.prepared();self.docker.lose='network'
        with self.assertRaises(RuntimeError):installer.execute()
        self.docker.networks.clear();before=list(self.docker.effects)
        with self.assertRaises(nb.Error):installer.execute()
        self.assertEqual(before,self.docker.effects)

    def test_foreign_pending_resource_refused(self):
        installer=self.prepared();self.docker.lose='network'
        with self.assertRaises(RuntimeError):installer.execute()
        next(iter(self.docker.networks.values()))['Labels'][nb.OWNER]='foreign'
        with self.assertRaises(nb.Error):installer.execute()
        self.assertFalse((self.root/'.data/two-a100/applied.json').exists())

    def test_unexpected_running_cell_refuses_publication(self):
        installer=self.prepared()
        def after(kind,name):
            if kind=='cell':next(v for v in self.docker.rows.values()if v['Name']=='/'+name)['State']['Running']=True
        self.docker.after=after
        with self.assertRaises(nb.Error):installer.execute()
        self.assertFalse((self.root/'.data/two-a100/applied.json').exists())

    def test_earlier_cell_started_later_refuses_final_publication(self):
        installer=self.prepared();calls=0
        def after(kind,name):
            nonlocal calls
            if kind=='cell':
                calls+=1
                if calls==21:next(iter(self.docker.rows.values()))['State']['Running']=True
        self.docker.after=after
        with self.assertRaises(nb.Error):installer.execute()
        self.assertFalse((self.root/'.data/two-a100/applied.json').exists())

    def test_ed25519_pair_is_fresh_and_matches(self):
        self.template['files']['training']={'kind':'ed25519-public','path':'.data/native-training-registry/public-key.pem','private_path':'.data/native-training-registry/private-key.pem'}
        self.prepared()
        from cryptography.hazmat.primitives import serialization
        public=serialization.load_pem_public_key((self.root/'.data/native-training-registry/public-key.pem').read_bytes())
        private=serialization.load_pem_private_key((self.root/'.data/native-training-registry/private-key.pem').read_bytes(),password=None)
        public.verify(private.sign(b'new-fixture-only'),b'new-fixture-only')

    def test_traversal_and_unknown_placeholders_refused(self):
        with self.assertRaises(nb.Error):nb.relative('.data/../foreign',data=True)
        with self.assertRaises(nb.Error):nb.expand('${SECRET:old}',{})

    def test_exact_explicit_v2_registry_creates_22_stopped_cells(self):
        self.template['cells']['research64k-bf16']=deepcopy(self.template['cells']['research'])
        installer=self.prepared();result=installer.execute()
        self.assertEqual(result['created_stopped_cells'],22)
        self.assertTrue(all(row['State']['Running']is False for row in self.docker.rows.values()))
        applied=nb.read_json(self.root/'.data/two-a100/applied.json',private=True)
        self.assertEqual(set(applied['cells']),ctl.REBUILD_V2_CELLS)


if __name__=='__main__':unittest.main()
