"""CPU-only captured Driver652 source and historical graph-geometry controls."""
import importlib.util,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent;BASE=HERE.parent
spec=importlib.util.spec_from_file_location('frozen_ex_v2_cpu_helpers',HERE/'test_extended_collector.py');v2=importlib.util.module_from_spec(spec);spec.loader.exec_module(v2)
SDK=v2.SDK

def fake_source():
 s=(BASE/'mock_model.c').read_text();helpers=v2.EX_HELPERS
 a='if(strcmp(test,"ex_exit_without_enter"))subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);'
 b=a+'\n if(capturing&&strcmp(test,"v3_missing_created")&&strcmp(test,"v3_captured_unbound_node"))graph_node(7,correlation-500+100,0);';assert helpers.count(a)==1;helpers=helpers.replace(a,b)
 a='subscriber(NULL,CUPTI_CB_DOMAIN_DRIVER_API,cbid,&d);}'
 b=a+'\n if(capturing&&!strcmp(test,"v3_captured_unbound_node"))graph_node(7,correlation-500+100,0);'
 assert helpers.count(a)==1;helpers=helpers.replace(a,b)
 helpers=helpers.replace('!strcmp(test,"ex_driver_failed")?','(!strcmp(test,"ex_driver_failed")||!strcmp(test,"v3_captured_driver_failed"))?')
 helpers=helpers.replace('if(strcmp(test,"ex_missing_exit"))','if(strcmp(test,"ex_missing_exit")&&strcmp(test,"v3_captured_missing_exit"))')
 helpers=helpers.replace('static void extended_runtime_launch(unsigned correlation){','static void extended_runtime_launch(unsigned correlation,unsigned target_stream){').replace('c.stream=(cudaStream_t)3;','c.stream=(cudaStream_t)(uintptr_t)target_stream;').replace('correlation,3);','correlation,target_stream);').replace('correlation+2,3);','correlation+2,target_stream);')
 a='subscriber(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060,&d);'
 assert helpers.count(a)==2
 first='''if(!strcmp(test,"v3_runtime_enter_context"))d.contextUid=10;
 if(!strcmp(test,"v3_runtime_enter_handle"))d.context=(CUcontext)2;
 '''+a
 helpers=helpers.replace(a,first,1)
 a='d.callbackSite=CUPTI_API_EXIT;subscriber(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,CUPTI_RUNTIME_TRACE_CBID_cudaLaunchKernelExC_v11060,&d);'
 b='''d.contextUid=!strcmp(test,"v3_runtime_exit_context")?10:9;d.context=!strcmp(test,"v3_runtime_exit_handle")?(CUcontext)2:(CUcontext)1;
 '''+a
 assert helpers.count(a)==1;helpers=helpers.replace(a,b)
 marker='static void runtime_capture(int beginning){';assert s.count(marker)==1;s=s.replace(marker,helpers+'\n'+marker)
 a='k->correlationId=correlation;k->graphId=graph;k->graphNodeId=node;';assert s.count(a)==1;s=s.replace(a,a+'k->gridX=k->gridY=k->gridZ=1;k->blockX=32;k->blockY=k->blockZ=1;k->dynamicSharedMemory=0;')
 a='else runtime_kernel(500+n,500+n,1);}runtime_capture(0);';b='else if(n==0&&(!strncmp(test,"v3_captured",11)||!strcmp(test,"v3_missing_created"))){if(!strcmp(test,"v3_captured_runtime"))extended_runtime_launch(500+n,1);else extended_driver_launch(500+n,1);}else runtime_kernel(500+n,500+n,1);}runtime_capture(0);';assert s.count(a)==1;s=s.replace(a,b)
 a=' capture_mark(20);capture_atexit_registration();';b=''' if(!strncmp(test,"v3_runtime",10)||!strcmp(test,"v3_eager_runtime")){extended_runtime_launch(8080,3);event(8080,3,0,0,8080);}
 if(!strcmp(test,"v3_captured_graph_cfg_bad"))records[17].blockX=64;
'''+a;assert s.count(a)==1;s=s.replace(a,b)
 s=s.replace('#include <unistd.h>','#include <unistd.h>\n#include <sys/mman.h>')
 a='static unsigned record_count,record_index,subscribed,flushed,drop_count;';assert s.count(a)==1;s=s.replace(a,a+'\nstatic unsigned excluded_fake_remaining;static CUpti_Activity*excluded_fake_kind;')
 a='if(record_index>=record_count)return CUPTI_ERROR_MAX_LIMIT_REACHED;';assert s.count(a)==1;s=s.replace(a,'if(record_index>=record_count&&excluded_fake_remaining){excluded_fake_remaining--;*record=excluded_fake_kind;return CUPTI_SUCCESS;}'+a)
 a='CUptiResult CUPTIAPI cuptiActivityEnable(CUpti_ActivityKind kind){(void)kind;return CUPTI_SUCCESS;}';assert s.count(a)==1;s=s.replace(a,'CUptiResult CUPTIAPI cuptiActivityEnable(CUpti_ActivityKind kind){return kind==CUPTI_ACTIVITY_KIND_MEMCPY?CUPTI_ERROR_NOT_SUPPORTED:CUPTI_SUCCESS;}')
 a=' capture_mark(20);capture_atexit_registration();';assert s.count(a)==1
 b=''' if(!strncmp(test,"v4_copy",7)||!strcmp(test,"v4_unknown48")){
  long pagesize=sysconf(_SC_PAGESIZE);if(pagesize<=0)return 90;void*guard=mmap(NULL,(size_t)pagesize*2,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);if(guard==MAP_FAILED||mprotect((char*)guard+pagesize,(size_t)pagesize,PROT_NONE))return 91;
  excluded_fake_kind=(CUpti_Activity*)((char*)guard+pagesize-sizeof(CUpti_Activity));excluded_fake_kind->kind=!strcmp(test,"v4_unknown48")?CUPTI_ACTIVITY_KIND_INTERNAL_LAUNCH_API:CUPTI_ACTIVITY_KIND_MEMCPY;
  excluded_fake_remaining=!strcmp(test,"v4_copy_bound")?524288u:!strcmp(test,"v4_copy_overflow")?524289u:1u;
 }
'''+a;s=s.replace(a,b)
 return s
class CapturedExtendedCollectorV4(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-ex-captured-cpu-');d=Path(cls.tmp.name);cls.binary=d/'fake';(d/'mock.c').write_text(fake_source());(d/'build_pins.h').write_text(''.join('#define '+k+' "'+'0'*64+'"\n'for k in('CAPTURE_BUILD_ID','CAPTURE_SOURCE_SHA256','CAPTURE_SDK_SHA256','CAPTURE_CRT_SHA256','CAPTURE_ADAPTER_SHA256')))
  cmd=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-pthread','-I'+str(d),'-I'+str(BASE),'-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),str(HERE/'collector_v4.c'),str(HERE/'creator_provenance_v3.c'),str(HERE/'source_authority_v3.c'),*[str(BASE/n)for n in('resource_nodes.c','request_index.c','diagnostic.c')],str(d/'mock.c'),'-Wl,--wrap=posix_memalign','-Wl,--wrap=getpid','-o',str(cls.binary)]
  r=subprocess.run(cmd,capture_output=True,timeout=45)
  if r.returncode:raise AssertionError(r.stderr.decode())
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],check=True,capture_output=True,text=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',dynamic)!=['libc.so.6']:raise AssertionError('CPU_ONLY_LIBC_REQUIRED')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def run_case(self,name,expected):
  r=subprocess.run([str(self.binary),name],capture_output=True,timeout=15);self.assertEqual(r.returncode,expected,(name,r.stderr[:600]));return json.loads(r.stderr)
 def test_legacy_creator_and_eager_runtime_paths_remain(self):
  for mode in ['positive','mixed_copy','v3_eager_runtime']:
   with self.subTest(mode=mode):self.assertTrue(self.run_case(mode,0)['index']['qualified'])
 def test_captured652_exact_closed_creator_join(self):
  v=self.run_case('v3_captured',0);self.assertEqual(v['schema_version'],'tulshe-cupti-indexed-maya-source-gpu0-extended-v3');self.assertEqual(v['creator_provenance']['policy'],'captured_driver_307_652_kernel_281_memcpy');f=next(f for f in v['creator_provenance']['frames']if f['driver_cbid']==652);l=next(l for l in v['launches']if l['driver_cbid']==652);self.assertTrue(l['capture_active']);self.assertEqual(f['derived_node_type'],0);self.assertEqual((f['enter_sequence'],f['exit_sequence']),(l['driver_entry_sequence'],l['driver_exit_sequence']));self.assertLess(f['enter_sequence'],f['created_sequence']);self.assertLess(f['created_sequence'],f['exit_sequence'])
 def test_calibrated_runtime_captured652_preserves_real_closed_alias(self):
  v=self.run_case('v3_captured_runtime',0);l=next(l for l in v['launches']if l['driver_cbid']==652);f=next(f for f in v['creator_provenance']['frames']if f['driver_cbid']==652);self.assertEqual((l['runtime_cbid'],l['runtime_result']),(430,0));self.assertTrue(l['capture_active']);self.assertLess(l['runtime_entry_sequence'],f['enter_sequence']);self.assertLess(f['enter_sequence'],f['created_sequence']);self.assertLess(f['created_sequence'],f['exit_sequence']);self.assertLess(f['exit_sequence'],l['runtime_exit_sequence'])
 def test_created_outside_closed652_frame_remains_unbound(self):
  v=self.run_case('v3_captured_unbound_node',2);self.assertFalse(v['index']['qualified']);self.assertFalse(v['creator_provenance']['complete']);self.assertEqual(v['creator_provenance']['error'],'CREATOR_NODE_MISSING');self.assertTrue(any(n['node_id']==100 and not n['source_budget_admitted'] for n in v['graph_nodes']))
 def test_historical_graph_clone_matches_captured_config(self):
  v=self.run_case('v3_captured',0);n=next(n for n in v['graph_nodes']if n['node_id']==200);self.assertEqual((n['source_graph_id'],n['source_node_id']),(7,100));self.assertTrue(n['source_budget_admitted']);self.assertEqual(len([k for k in v['kernels']if k['graph_node_id']==200]),4)
 def test_graph_geometry_mismatch_refuses(self):v=self.run_case('v3_captured_graph_cfg_bad',2);self.assertIn('EXTENDED_KERNEL_ACTIVITY_CONFIG_MISMATCH',v['errors'])
 def test_missing_source_create_and_unclosed_driver_refuse(self):
  for mode in ['v3_missing_created','v3_captured_missing_exit','v3_captured_driver_failed']:
   with self.subTest(mode=mode):v=self.run_case(mode,2);self.assertFalse(v['index']['qualified']);self.assertTrue(v['errors'])
 def test_runtime_entry_exit_context_uid_and_handle_must_match(self):
  for mode in ['v3_runtime_enter_context','v3_runtime_enter_handle','v3_runtime_exit_context','v3_runtime_exit_handle']:
   with self.subTest(mode=mode):v=self.run_case(mode,2);self.assertIn('EXTENDED_RUNTIME_ENTRY_EXIT_MISMATCH',v['errors'])
 def test_known_copy_kind_is_diagnostic_count_without_payload_read(self):
  v=self.run_case('v4_copy_one',0);self.assertEqual(v['excluded_memcpy_activity_records'],1);self.assertFalse(v['copy_activity_collected']);self.assertTrue(v['copy_intervals_excluded_from_kernel_union']);self.assertEqual(v['unknown_activity_kinds'],0);self.assertEqual(v['unknown_activity_kind_values'],[])
 def test_excluded_copy_records_do_not_change_kernel_union_or_source_roles(self):
  a=self.run_case('positive',0);b=self.run_case('v4_copy_one',0);self.assertEqual(a['excluded_memcpy_activity_records'],0);self.assertEqual(a['kernels'],b['kernels']);self.assertEqual(a['model_attribution'],b['model_attribution']);self.assertEqual(a['index']['kernel_union_ns'],b['index']['kernel_union_ns']);self.assertEqual(a['graph_nodes'],b['graph_nodes'])
 def test_copy_diagnostic_counter_exact_bound(self):
  v=self.run_case('v4_copy_bound',0);self.assertEqual(v['excluded_memcpy_activity_records'],524288);self.assertTrue(v['index']['qualified'])
 def test_copy_diagnostic_counter_overflow_refuses_without_wrap(self):
  v=self.run_case('v4_copy_overflow',2);self.assertEqual(v['excluded_memcpy_activity_records'],524288);self.assertIn('EXCLUDED_MEMCPY_ACTIVITY_QUOTA',v['errors']);self.assertFalse(v['index']['qualified'])
 def test_internal_launch48_stays_unknown_and_unqualified(self):
  v=self.run_case('v4_unknown48',2);self.assertEqual(v['excluded_memcpy_activity_records'],0);self.assertEqual(v['unknown_activity_kind_values'],[48]);self.assertIn('UNEXPECTED_ACTIVITY_KIND',v['errors']);self.assertFalse(v['index']['qualified'])
 def test_uncalibrated_launch_variant_still_refuses(self):self.assertFalse(self.run_case('unqualified_launch_variant',2)['index']['qualified'])
if __name__=='__main__':unittest.main()
