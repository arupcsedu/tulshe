"""Inspect and exercise control helpers only in an owned libc-only CPU fixture."""
import json,os,re,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
SDK=Path(os.environ.get('TULSHE_CUPTI_TEST_SDK',str(HERE.parents[2]/'.data/remaining-20261210/cupti128-sdk'))).resolve()/'site-packages'
HARNESS=r'''
#define main native_control_unused_original_main
#include "@SOURCE@"
#undef main
CUptiResult CUPTIAPI cuptiGetStreamIdEx(CUcontext c,CUstream s,uint8_t p,uint32_t*out){(void)c;(void)p;*out=(uint32_t)(uintptr_t)s;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetContextId(CUcontext c,uint32_t*out){(void)c;*out=9;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphId(CUgraph g,uint32_t*out){*out=(uint32_t)(uintptr_t)g;return CUPTI_SUCCESS;}
CUptiResult CUPTIAPI cuptiGetGraphNodeId(CUgraphNode n,uint64_t*out){*out=(uint64_t)(uintptr_t)n;return CUPTI_SUCCESS;}
static CUpti_ActivityKernel9 cpu_activity;static int cpu_activity_pending;
CUptiResult CUPTIAPI cuptiActivityGetNextRecord(uint8_t*b,size_t n,CUpti_Activity**out){(void)b;(void)n;if(cpu_activity_pending){cpu_activity_pending=0;*out=(CUpti_Activity*)&cpu_activity;return CUPTI_SUCCESS;}return CUPTI_ERROR_MAX_LIMIT_REACHED;}
CUptiResult CUPTIAPI cuptiActivityGetNumDroppedRecords(CUcontext c,uint32_t s,size_t*out){(void)c;(void)s;*out=0;return CUPTI_SUCCESS;}
int main(int argc,char**argv){
 if(argc<2)return 64;
 if(!strcmp(argv[1],"uuid")){CUuuid u={{0}};for(unsigned i=0;i<16;i++)u.bytes[i]=(char)i;char out[48];format_uuid(&u,out);printf("{\"valid\":%d,\"bad\":%d,\"null\":%d,\"formatted\":\"%s\"}\n",uuid_expected("GPU-00000000-0000-0000-0000-000000000000"),uuid_expected("GPU-00000000-0000-0000-0000-00000000000G"),uuid_expected(NULL),out);return 0;}
 if(!strcmp(argv[1],"configs")){Config result={0};CUstream stream=NULL;CUlaunchConfig c={0};c.gridDimX=7;c.gridDimY=2;c.gridDimZ=1;c.blockDimX=32;c.blockDimY=c.blockDimZ=1;c.hStream=(CUstream)3;c.attrs=(CUlaunchAttribute*)1;c.numAttrs=0;cuLaunchKernelEx_params p={&c,(CUfunction)1,NULL,NULL};int a=config_driver(&p,&result,&stream);cudaLaunchConfig_t rc={0};rc.dynamicSmemBytes=(size_t)UINT32_MAX+1u;cudaLaunchKernelExC_v11060_params rp={&rc,(void*)1,NULL};printf("{\"driver\":%d,\"grid_x\":%u,\"stream\":%u,\"runtime_overflow\":%d}\n",a,result.grid[0],(unsigned)(uintptr_t)stream,config_runtime(&rp,&result,&stream));return 0;}
 if(!strcmp(argv[1],"negative_activity")){state.pool[0]=malloc(BUFFER_BYTES);if(!state.pool[0])return 65;state.busy[0]=state.outstanding=1;cpu_activity.kind=CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL;cpu_activity.dynamicSharedMemory=-1;cpu_activity_pending=1;complete_buffer(NULL,0,state.pool[0],BUFFER_BYTES,sizeof(cpu_activity));printf("{\"signed_shared\":%d,\"errors\":%u,\"returned\":%u}\n",state.kernels[0].shared,atomic_load(&state.errors),state.returned);free(state.pool[0]);return 0;}
 if(!strcmp(argv[1],"receipt")){
  if(argc!=3)return 64;
  CUlaunchConfig cfg={0};cfg.gridDimX=cfg.gridDimY=cfg.gridDimZ=1;cfg.blockDimX=32;cfg.blockDimY=cfg.blockDimZ=1;cfg.hStream=(CUstream)3;cuLaunchKernelEx_params p={&cfg,(CUfunction)1,NULL,NULL};CUresult result=CUDA_SUCCESS;CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_ENTER;d.functionParams=&p;d.functionReturnValue=&result;d.context=(CUcontext)1;d.contextUid=9;d.correlationId=77;phase(1);callback(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx,&d);d.callbackSite=CUPTI_API_EXIT;callback(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuLaunchKernelEx,&d);
  /* Unknown Runtime callback can have a pointer return. Do not dereference it. */
  d.functionParams=NULL;d.functionReturnValue=(void*)1;callback(NULL,CUPTI_CB_DOMAIN_RUNTIME_API,(CUpti_CallbackId)999,&d);
  if(!write_receipt(argv[2],"paired"))return 74;
  unsigned before=atomic_load(&state.errors);bad();printf("{\"errors_incremented\":%u,\"exclusive_second_write\":%d}\n",atomic_load(&state.errors)-before,write_receipt(argv[2],"paired"));return 0;
 }
 return 64;
}
'''
class NativeControlCPU(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-native-control-helpers-');d=Path(cls.tmp.name);cls.binary=d/'helpers';c=d/'helpers.c';c.write_text(HARNESS.replace('@SOURCE@',str(HERE/'native_control.c')))
  cmd=['/usr/bin/cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-fno-common','-ffunction-sections','-fdata-sections','-pthread','-I'+str(SDK/'nvidia/cuda_cupti/include'),'-I'+str(SDK/'nvidia/cuda_runtime/include'),'-I'+str(SDK/'triton/backends/nvidia/include'),str(c),'-Wl,--gc-sections','-o',str(cls.binary)]
  r=subprocess.run(cmd,capture_output=True,timeout=30)
  if r.returncode:raise AssertionError(r.stderr.decode())
  dynamic=subprocess.run(['/usr/bin/readelf','-d',str(cls.binary)],capture_output=True,check=True,text=True,timeout=10).stdout
  if re.findall(r'Shared library: \[(.*?)\]',dynamic)!=['libc.so.6']:raise AssertionError('NO_TARGET_GPU_LIBRARY_DEPENDENCY')
 @classmethod
 def tearDownClass(cls):cls.tmp.cleanup()
 def fixture(self,*args):return json.loads(subprocess.run([str(self.binary),*args],capture_output=True,check=True,text=True,timeout=10).stdout)
 def test_uuid_validation_and_format_are_bounded(self):
  r=self.fixture('uuid');self.assertEqual((r['valid'],r['bad'],r['null']),(1,0,0));self.assertEqual(r['formatted'],'GPU-00010203-0405-0607-0809-0a0b0c0d0e0f')
 def test_config_readers_keep_original_geometry_and_reject_size_overflow(self):self.assertEqual(self.fixture('configs'),{'driver':1,'grid_x':7,'stream':3,'runtime_overflow':0})
 def test_raw_writer_custody_actual_callback_fields_and_unknown_return(self):
  output=Path(self.tmp.name)/'raw.json';r=self.fixture('receipt',str(output));self.assertEqual(r,{'errors_incremented':1,'exclusive_second_write':0});v=json.loads(output.read_bytes());self.assertEqual(output.stat().st_mode&0o777,0o600);self.assertEqual(v['schema_version'],'tulshe-cupti-extended-launch-control-raw-v1');self.assertNotIn('passed',v);self.assertFalse(v['finalization']['full_process_measurement']);self.assertEqual([x['site']for x in v['callbacks']],[0,1,1]);self.assertIsNone(v['callbacks'][0]['result']);self.assertEqual(v['callbacks'][1]['result'],0);self.assertIsNone(v['callbacks'][2]['result']);self.assertEqual(v['callbacks'][1]['config'],{'grid':[1,1,1],'block':[32,1,1],'shared_memory_bytes':0,'attribute_count':0})
 def test_negative_activity_shared_bytes_remain_signed_and_refused(self):
  r=self.fixture("negative_activity");self.assertEqual(r["signed_shared"],-1);self.assertGreater(r["errors"],0);self.assertEqual(r["returned"],1)
 def test_native_source_retains_explicit_placement_optin_and_documented_runtime(self):
  s=(HERE/'native_control.c').read_text();self.assertIn('getpid()!=1',s);self.assertIn('TULSHE_EXTENDED_CALIBRATION_GPU0',s);self.assertIn('cudaLibraryGetKernel(&runtime_kernel',s);self.assertIn('(const void*)runtime_kernel',s);self.assertNotIn('cuDevicePrimaryCtxReset',s);self.assertIn('CUPTI_ACTIVITY_KIND_INTERNAL_LAUNCH_API',s);self.assertIn('atomic_fetch_add(&state.errors,1)',s)
if __name__=='__main__':unittest.main()
