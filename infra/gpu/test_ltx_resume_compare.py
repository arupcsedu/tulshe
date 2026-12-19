"""Standalone CPU comparison controls; synthetic evidence is not native proof.

Run with unittest (no pytest dependency) in the approved CPU-only Torch image
to execute the tensor cases. The metadata/fault cases also run without Torch.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from infra.gpu import ltx_resume_compare as compare
from ml.ltx_lab import campaign

try:
    import torch
    from safetensors.torch import save as safe_save
except ImportError:
    torch=None;safe_save=None


def write(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.write_bytes(raw);path.chmod(0o600)
    return {'sha256':hashlib.sha256(raw).hexdigest(),'size_bytes':len(raw)}


def dump(path,value):return write(path,compare.packed(value))


class Evidence:
    def __init__(self,root,*,different_optimizer=False,reverse_midpoint_pickle=False,physical_device=4):
        self.root=root;self.different_optimizer=different_optimizer;self.reverse_midpoint_pickle=reverse_midpoint_pickle
        self.records=[]
        for i,split in [(0,'train'),(1,'train'),(2,'validation'),(3,'validation')]:
            self.records.append({'dataset_id':campaign.DATASET_ID,'sample_id':f'scn{i:05d}-cam00',
                'group_id':f'scn{i:05d}','split':split,'caption_minimal':'Original synthetic fixture.',
                'caption_structured':'Original synthetic fixed scene.','camera':{'motion_class':'static'},
                'camera_windows':{str(n):{'motion_class':'static','caption':'The camera remains fixed.'}for n in [17,49,60]}})
        self.config=campaign.freeze_run('S02',self.records,'a'*64,steps=4,validation_ids=[r['sample_id']for r in self.records if r['split']=='validation'],
            max_wall_seconds=300,max_output_bytes=8*1024**3,deterministic=True,physical_device=physical_device)
        self.profile={'id':'rank8','config':self.config,'operations':{role:'rank8-'+role for role in ['fresh','interrupted','resumed']}}
        self.plan={'schema_version':compare.SCHEMA,'source_commit':'1'*40,'device':physical_device,
            'base_revision':'49b093a39c19169a8a81721dcc541e07e945232f',
            'gpu_uuid':('GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'if physical_device==0
                        else'GPU-65be4c86-ba09-d1e9-808c-982249492645'),'image_digest':'sha256:'+'b'*64,
            'executor_digest':'c'*64,'engine_digest':'d'*64,'source_manifest_digest':'e'*64,
            'comparator_sha256':hashlib.sha256(Path(compare.__file__).read_bytes()).hexdigest(),
            'host_probe_root':str(root),'profiles':[self.profile],'maximum_native_operations':3,'expected_new_updates':8}
        self.order=compare.digest(campaign.training_order(self.records,self.config['recipe'],4))
        self.identities={}
        for role in ['fresh','interrupted','resumed']:self.arm(role)
        self.plan_path=root/'plan.json';self.pin=dump(self.plan_path,self.plan)['sha256']

    def checkpoint(self,path,step,role):
        weights={'block.lora_A.weight':torch.tensor([[.1,-0.]],dtype=torch.float32)}if torch else None
        if torch:
            state={'optimizer':{'state':{0:{'step':torch.tensor(float(step)),
                'exp_avg':torch.tensor([.2 if not(self.different_optimizer and role=='resumed')else .3])}},
                'param_groups':[{'lr':.0001,'params':[0]}]},'cpu_rng':torch.arange(16,dtype=torch.uint8),
                'cuda_rng':torch.arange(24,dtype=torch.uint8),'step':step,'losses':[.4,.3,.2,.1][:step],
                'grad_norms':[.2,.18,.16,.14][:step]}
            if self.reverse_midpoint_pickle and role=='interrupted':state=dict(reversed(list(state.items())))
            buffer=io.BytesIO();torch.save(state,buffer);state_blob=buffer.getvalue();weights_blob=safe_save(weights)
        else:state_blob=b'OPAQUE SYNTHETIC STATE';weights_blob=b'OPAQUE SYNTHETIC WEIGHTS'
        files={name:write(path/name,blob)for name,blob in [('weights.safetensors',weights_blob),('state.pt',state_blob)]}
        manifest={'schema_version':'ltx-kubric-checkpoint-v1',**{k:self.config[k]for k in
            ['config_digest','recipe_digest','dataset_digest','records_digest']},'step':step,
            'sample_order_digest':self.order,'files':files,'resume_qualification':False}
        manifest_sha=dump(path/'manifest.json',manifest)['sha256']
        return {'path':path.name,'manifest_sha256':manifest_sha,'step':step,'files':files},weights_blob

    def arm(self,role):
        folder=self.root/self.profile['operations'][role];training=folder/'output/training'
        action='kprobe_'+hashlib.sha256(role.encode()).hexdigest()[:32]
        scope={'records_digest':self.config['records_digest'],'expected_manifest_digest':self.config['dataset_digest'],
            'test_records_opened':False,'sealed_test_media_accessed':False}
        intent={**{k:self.plan[k]for k in ['image_digest','executor_digest','engine_digest','source_manifest_digest','gpu_uuid']},
            **{k:self.config[k]for k in ['config_digest','dataset_digest','recipe_digest','matrix_digest','trial_id','steps']},
            'base_revision':'49b093a39c19169a8a81721dcc541e07e945232f','device':self.plan['device'],'native_action_id':action,
            'training_seed':42,'stop_after_checkpoint':role=='interrupted',
            'stop_after_checkpoint_step':2 if role=='interrupted'else None,
            'resume_checkpoint':self.identities.get('interrupted')if role=='resumed'else None,
            'resume_source_path':str(self.root/self.profile['operations']['interrupted']/'output/training/checkpoints/step-00002')if role=='resumed'else None,
            'deterministic_policy':self.config['deterministic_policy'],'dataset_input_scope_digest':compare.digest(scope)}
        intent_sha=dump(folder/'inputs/intent.json',intent)['sha256']
        dump(folder/'inputs/config.json',self.config);dump(folder/'inputs/records.json',self.records)
        dump(folder/'inputs/dataset-input-scope.json',scope)
        dump(folder/'container.json',{'id':hashlib.sha256(('container-'+role).encode()).hexdigest(),'native_action_id':action})
        state='failed'if role=='interrupted'else'completed'
        native={'state':state,'intent_sha256':intent_sha,'child_reaped':True,'forced_termination':False,
            'cuda_synchronized_before_exit':True,'mutex_held_through_cuda_drain':True}
        child={'state':state,'intent_sha256':intent_sha,'cuda_synchronized_before_exit':True}
        cache={'fixture-video.safetensors':write(training/'cache/fixture-video.safetensors',b'SYNTHETIC CACHE')}
        dump(training/'cache/manifest.json',cache)
        dump(folder/'dataset-input-cleanup.json',{'snapshot_removed':True,'original_start_sent':True,
            'original_drain_confirmed':True,'native_action_id':action,'input_scope_digest':compare.digest(scope)})
        if role in {'fresh','interrupted'}:
            mid,_=self.checkpoint(training/'checkpoints/step-00002',2,role)
        if role=='interrupted':
            identity={'step':2,'manifest_sha256':mid['manifest_sha256'],'files':mid['files'],'sample_order_digest':self.order}
            self.identities[role]=identity
            marker={'schema_version':'tulshe-ltx-campaign-probe-checkpoint-interruption-v1',
                'native_action_id':action,'intent_sha256':intent_sha,'config_digest':self.config['config_digest'],
                'step':2,'checkpoint':identity,'all_checkpoint_files_and_directories_fsynced':True,
                'trigger':'next-engine-guard-after-committed-midpoint'}
            marker_sha=dump(folder/'output/checkpoint-interruption.json',marker)['sha256']
            child.update(error_class='InterruptedError',error_code='PROBE_EXPECTED_CHECKPOINT_INTERRUPTION',
                checkpoint_interruption_sha256=marker_sha)
            dump(folder/'failed.json',{'native_action_id':action,'drain_confirmed':True,'prior_profile_restored':True,
                'child':child,'expected_checkpoint_interruption':True})
            dump(folder/'host-failure.json',{'native_action_id':action,'intent_sha256':intent_sha,
                'error_code':'PROBE_EXPECTED_CHECKPOINT_INTERRUPTION','start_sent':True,
                'cuda_drain_confirmed':True,'prior_profile_restored':True})
        else:
            final,adapter=self.checkpoint(training/'checkpoints/step-00004',4,role)
            adapter_sha=write(training/'adapter_model.safetensors',adapter)['sha256']
            observed={k:v for k,v in self.config['deterministic_policy'].items()if k not in
                {'schema_version','cublas_workspace_config','unmasked_attention','masked_attention'}}
            observed['attention']={'module_count':1,'unmasked_labels':['SDPA[MATH]'],'masked_labels':['SDPA[MATH]']}
            result={'config_digest':self.config['config_digest'],'physical_device':self.plan['device'],'physical_uuid':self.plan['gpu_uuid'],
                'deterministic_policy':self.config['deterministic_policy'],'deterministic_runtime':observed,
                'training':{'updates':4,'optimizer_steps':4,'new_updates':4 if role=='fresh'else 2,
                    'adapter_delta_l2':.1,'trainable_parameters':2,'sample_order_digest':self.order,
                    'losses':[.4,.3,.2,.1],'grad_norms':[.2,.18,.16,.14],
                    'sigmas_for_new_updates':[.1,.2,.3,.4]if role=='fresh'else[.3,.4],
                    'captions_retained_for_new_updates':[True]* (4 if role=='fresh'else 2)},
                'final_checkpoint':final,'adapter_sha256':adapter_sha,
                'resumed_from':{'step':2,'manifest_sha256':self.identities['interrupted']['manifest_sha256']}if role=='resumed'else None}
            result_sha=dump(training/'result.json',result)['sha256']
            receipt={**{k:intent[k]for k in ['image_digest','executor_digest','engine_digest','base_revision','device','gpu_uuid',
                'config_digest','dataset_digest','recipe_digest','matrix_digest','trial_id','steps']},
                'status':'completed','native_action_id':action,'intent_sha256':intent_sha,'result_sha256':result_sha,
                'custody':{'mutex_held_through_cuda_drain':True,'drain_confirmed':True,'prior_profile_restored':True}}
            receipt['qualification']={**{k:result['training'][k]for k in ['updates','new_updates','grad_norms',
                'trainable_parameters','adapter_delta_l2']},'adapter_sha256':adapter_sha,'all_finite':True}
            dump(folder/'receipt.json',receipt)
        dump(folder/'output/container-receipt.json',native);dump(folder/'output/child-receipt.json',child)


class MetadataControls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.e=Evidence(self.root)
    def tearDown(self):self.temp.cleanup()
    def test_all_three_arm_metadata_and_hashes_validate(self):
        plan=compare.validate_plan(self.e.plan_path,self.e.pin)
        for role,name in self.e.profile['operations'].items():
            result=compare.inspect_operation(self.root,name,role,self.e.profile,plan)
            self.assertIn('native_action_id',result)
    def test_external_plan_pin_cannot_be_self_replaced(self):
        with self.assertRaisesRegex(ValueError,'PLAN_HASH'):compare.validate_plan(self.e.plan_path,'0'*64)
    def test_hash_failure_precedes_any_tensor_loading(self):
        path=self.root/'rank8-fresh/output/training/checkpoints/step-00004/state.pt';write(path,b'CORRUPT STATE')
        with self.assertRaisesRegex(ValueError,'CONTENT_HASH|PRIVATE_FILE'):
            compare.compare(self.root,self.e.plan_path,self.e.pin,'rank8')
    def test_unknown_profile_fails_closed(self):
        with self.assertRaisesRegex(ValueError,'PROFILE'):
            compare.compare(self.root,self.e.plan_path,self.e.pin,'other')
    def test_interrupted_arm_cannot_contain_a_final_result(self):
        dump(self.root/'rank8-interrupted/output/training/result.json',{'state':'completed'})
        with self.assertRaisesRegex(ValueError,'INTERRUPTED_NOT_COMPLETED'):
            compare.inspect_operation(self.root,'rank8-interrupted','interrupted',self.e.profile,self.e.plan)
    def test_copied_container_identity_is_not_a_distinct_original_operation(self):
        path=self.root/'rank8-resumed/container.json';body=compare.read_json(path)
        body['id']=compare.read_json(self.root/'rank8-fresh/container.json')['id'];dump(path,body)
        with self.assertRaisesRegex(ValueError,'DISTINCT_NATIVE_IDENTITIES'):
            compare.compare(self.root,self.e.plan_path,self.e.pin,'rank8')
    def test_live_cache_corruption_is_rejected(self):
        write(self.root/'rank8-resumed/output/training/cache/fixture-video.safetensors',b'CHANGED')
        with self.assertRaisesRegex(ValueError,'CONTENT_HASH|PRIVATE_FILE'):
            compare.inspect_operation(self.root,'rank8-resumed','resumed',self.e.profile,self.e.plan)
    def test_same_checkpoint_hash_does_not_allow_fresh_source_path_substitution(self):
        directory=self.root/'rank8-resumed';intent=compare.read_json(directory/'inputs/intent.json')
        intent['resume_source_path']=str(self.root/'rank8-fresh/output/training/checkpoints/step-00002')
        newsha=dump(directory/'inputs/intent.json',intent)['sha256']
        for suffix in ['receipt.json','output/container-receipt.json','output/child-receipt.json']:
            path=directory/suffix;body=compare.read_json(path);body['intent_sha256']=newsha;dump(path,body)
        with self.assertRaisesRegex(ValueError,'RESUMED_FROM_INTERRUPTED'):
            compare.compare(self.root,self.e.plan_path,self.e.pin,'rank8')
    def test_private_reader_rejects_links_and_public_files(self):
        path=self.root/'public';write(path,b'private');path.chmod(0o644)
        with self.assertRaisesRegex(ValueError,'PRIVATE_FILE'):compare.private_bytes(path)
        link=self.root/'link';link.symlink_to(path)
        with self.assertRaisesRegex(ValueError,'PATH'):compare.private_bytes(link)
    def test_fifo_is_rejected_without_blocking(self):
        path=self.root/'fifo';os.mkfifo(path,0o600)
        with self.assertRaisesRegex(ValueError,'PRIVATE_FILE'):compare.private_bytes(path)
    def test_observed_integer_one_is_not_a_boolean_determinism_flag(self):
        directory=self.root/'rank8-fresh';path=directory/'output/training/result.json';body=compare.read_json(path)
        body['deterministic_runtime']['deterministic_algorithms']=1
        newsha=dump(path,body)['sha256'];receipt=compare.read_json(directory/'receipt.json');receipt['result_sha256']=newsha;dump(directory/'receipt.json',receipt)
        with self.assertRaisesRegex(ValueError,'OBSERVED_DETERMINISM'):
            compare.inspect_operation(self.root,'rank8-fresh','fresh',self.e.profile,self.e.plan)


class DeviceMetadataControls(unittest.TestCase):
    def test_both_explicit_devices_validate_all_three_original_arms(self):
        for device in [0,4]:
            with self.subTest(device=device),tempfile.TemporaryDirectory()as tmp:
                e=Evidence(Path(tmp),physical_device=device)
                plan=compare.validate_plan(e.plan_path,e.pin)
                for role,name in e.profile['operations'].items():
                    observed=compare.inspect_operation(e.root,name,role,e.profile,plan)
                    self.assertEqual(observed['intent']['device'],device)
    def test_plan_and_direct_inspection_reject_boolean_float_or_foreign_device(self):
        for device in [False,True,0.,4.,1,2,'0',None]:
            with self.subTest(device=device),tempfile.TemporaryDirectory()as tmp:
                e=Evidence(Path(tmp),physical_device=0);e.plan['device']=device
                sha=dump(e.plan_path,e.plan)['sha256']
                with self.assertRaisesRegex(ValueError,'PLAN_BINDING'):
                    compare.validate_plan(e.plan_path,sha)
                with self.assertRaisesRegex(ValueError,'COMPARISON_DEVICE'):
                    compare.inspect_operation(e.root,'rank8-fresh','fresh',e.profile,e.plan)
    def test_plan_cannot_relabel_a_hash_bound_gpu4_config_as_gpu0(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp));e.plan['device']=0
            sha=dump(e.plan_path,e.plan)['sha256']
            with self.assertRaisesRegex(ValueError,'CONFIG_PLAN'):
                compare.validate_plan(e.plan_path,sha)
    def test_gpu0_intent_cannot_use_another_device_or_source(self):
        for field,value in [('device',4),('device',False),('gpu_uuid','GPU-65be4c86-ba09-d1e9-808c-982249492645'),
                            ('image_digest','sha256:'+'f'*64),('executor_digest','f'*64),('engine_digest','f'*64)]:
            with self.subTest(field=field,value=value),tempfile.TemporaryDirectory()as tmp:
                e=Evidence(Path(tmp),physical_device=0);folder=e.root/'rank8-fresh'
                intent=compare.read_json(folder/'inputs/intent.json');intent[field]=value
                intent_sha=dump(folder/'inputs/intent.json',intent)['sha256']
                for name in ['receipt.json','output/container-receipt.json','output/child-receipt.json']:
                    body=compare.read_json(folder/name);body['intent_sha256']=intent_sha;dump(folder/name,body)
                with self.assertRaisesRegex(ValueError,'INTENT_PINS'):
                    compare.inspect_operation(e.root,'rank8-fresh','fresh',e.profile,e.plan)
    def test_gpu0_result_and_receipt_device_types_are_strict(self):
        for target,device in [('result',4),('result',False),('receipt',4),('receipt',False)]:
            with self.subTest(target=target,device=device),tempfile.TemporaryDirectory()as tmp:
                e=Evidence(Path(tmp),physical_device=0);folder=e.root/'rank8-fresh'
                receipt=compare.read_json(folder/'receipt.json')
                if target=='result':
                    result=compare.read_json(folder/'output/training/result.json');result['physical_device']=device
                    receipt['result_sha256']=dump(folder/'output/training/result.json',result)['sha256']
                else:receipt['device']=device
                dump(folder/'receipt.json',receipt)
                with self.assertRaisesRegex(ValueError,'RESULT_PINS|COMPLETED_RECEIPT_PINS'):
                    compare.inspect_operation(e.root,'rank8-fresh','fresh',e.profile,e.plan)
    def test_gpu4_checkpoint_cannot_resume_a_new_gpu0_config(self):
        with tempfile.TemporaryDirectory()as tmp:
            e4=Evidence(Path(tmp)/'gpu4');e0=Evidence(Path(tmp)/'gpu0',physical_device=0)
            path=e4.root/'rank8-interrupted/output/training/checkpoints/step-00002'
            with self.assertRaisesRegex(ValueError,'CHECKPOINT_BINDING'):
                compare._checkpoint(path,e0.config,step=2,order_digest=e0.order)
    def test_gpu0_completed_result_requires_the_planned_physical_uuid(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp),physical_device=0);folder=e.root/'rank8-fresh'
            result=compare.read_json(folder/'output/training/result.json')
            result['physical_uuid']='GPU-65be4c86-ba09-d1e9-808c-982249492645'
            result_sha=dump(folder/'output/training/result.json',result)['sha256']
            receipt=compare.read_json(folder/'receipt.json');receipt['result_sha256']=result_sha;dump(folder/'receipt.json',receipt)
            with self.assertRaisesRegex(ValueError,'RESULT_PINS'):
                compare.inspect_operation(e.root,'rank8-fresh','fresh',e.profile,e.plan)


@unittest.skipIf(torch is None or safe_save is None,'Actual CPU Torch/safetensors environment required')
class TensorControls(unittest.TestCase):
    def test_exact_gpu0_three_arm_comparison_reports_gpu0_without_cuda(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp),physical_device=0);report=compare.compare(e.root,e.plan_path,e.pin,'rank8')
            self.assertTrue(report['passed'],report);self.assertEqual(report['physical_device'],0)
            self.assertFalse(torch.cuda.is_initialized())
    def test_distinct_valid_adapter_headers_are_diagnostic_not_state_failure(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp));directory=e.root/'rank8-resumed'
            blob=safe_save({'block.lora_A.weight':torch.tensor([[.1,-0.]],dtype=torch.float32)},
                metadata={'synthetic_fixture':'alternative-header-same-decoded-weights'})
            adapter_sha=write(directory/'output/training/adapter_model.safetensors',blob)['sha256']
            result=compare.read_json(directory/'output/training/result.json');result['adapter_sha256']=adapter_sha
            result_sha=dump(directory/'output/training/result.json',result)['sha256']
            receipt=compare.read_json(directory/'receipt.json');receipt['result_sha256']=result_sha
            receipt['qualification']['adapter_sha256']=adapter_sha;dump(directory/'receipt.json',receipt)
            report=compare.compare(e.root,e.plan_path,e.pin,'rank8')
            self.assertTrue(report['passed'],report)
            self.assertFalse(report['serialization_diagnostics']['adapter_file_sha256_equal'])
    def test_state_deserialization_is_weights_only_cpu_from_verified_buffers(self):
        from unittest.mock import patch
        calls=[];original=torch.load
        def checked(buffer,**kwargs):
            self.assertIsInstance(buffer,io.BytesIO)
            self.assertEqual(kwargs,{'map_location':'cpu','weights_only':True})
            calls.append(True);return original(buffer,**kwargs)
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp))
            with patch.object(torch,'load',side_effect=checked):
                self.assertTrue(compare.compare(e.root,e.plan_path,e.pin,'rank8')['passed'])
        self.assertEqual(len(calls),4)
    def test_exact_three_arm_state_comparison(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp));r=compare.compare(e.root,e.plan_path,e.pin,'rank8')
            self.assertTrue(r['passed'],r);self.assertFalse(torch.cuda.is_initialized())
    def test_distinct_pickle_bytes_with_identical_decoded_state_are_allowed(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp),reverse_midpoint_pickle=True)
            a=e.root/'rank8-fresh/output/training/checkpoints/step-00002/state.pt'
            b=e.root/'rank8-interrupted/output/training/checkpoints/step-00002/state.pt'
            self.assertNotEqual(compare.file_sha(a),compare.file_sha(b))
            self.assertTrue(compare.compare(e.root,e.plan_path,e.pin,'rank8')['passed'])
    def test_changed_optimizer_is_a_failed_comparison_not_a_success(self):
        with tempfile.TemporaryDirectory()as tmp:
            e=Evidence(Path(tmp),different_optimizer=True);r=compare.compare(e.root,e.plan_path,e.pin,'rank8')
            self.assertFalse(r['passed']);self.assertFalse(r['checks']['final_optimizer'])
    def test_signed_zero_scalar_and_tensor_bytes_are_not_equal(self):
        self.assertFalse(compare.exact(0.,-0.))
        self.assertFalse(compare.exact(torch.tensor([0.]),torch.tensor([-0.])))
    def test_tensor_dtype_shape_and_nested_scalar_types_are_not_erased(self):
        self.assertFalse(compare.exact(torch.tensor([1]),torch.tensor([1.],dtype=torch.float32)))
        self.assertFalse(compare.exact(torch.tensor([1]),torch.tensor([[1]])))
        self.assertFalse(compare.exact({'value':True},{'value':1}))


if __name__=='__main__':unittest.main(verbosity=2)
