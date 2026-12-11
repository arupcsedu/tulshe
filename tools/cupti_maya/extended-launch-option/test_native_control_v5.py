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

static unsigned fake_memset_valid;
static const char*fake_fail="";static unsigned fake_launches,fake_library_ready,fake_value,fake_runtime_config_valid;static const char*fake_order[8];static unsigned fake_order_count;
static int fake_call(const char*name){if(fake_order_count<8)fake_order[fake_order_count++]=name;return !strcmp(fake_fail,name);}
cudaError_t CUDARTAPI cudaLibraryLoadData(cudaLibrary_t*l,const void*c,enum cudaJitOption*j,void**v,unsigned n,enum cudaLibraryOption*o,void**w,unsigned m){(void)c;(void)j;(void)v;(void)n;(void)o;(void)w;(void)m;if(fake_call("load"))return cudaErrorInvalidValue;*l=(cudaLibrary_t)9;return cudaSuccess;}
cudaError_t CUDARTAPI cudaLibraryGetKernel(cudaKernel_t*k,cudaLibrary_t l,const char*n){(void)l;(void)n;if(fake_call("kernel"))return cudaErrorInvalidValue;*k=(cudaKernel_t)11;fake_library_ready=1;return cudaSuccess;}
CUresult CUDAAPI cuStreamBeginCapture(CUstream s,CUstreamCaptureMode m){(void)s;(void)m;return fake_call("begin")?CUDA_ERROR_INVALID_VALUE:CUDA_SUCCESS;}
CUresult CUDAAPI cuLaunchKernelEx(const CUlaunchConfig*c,CUfunction f,void**a,void**e){(void)c;(void)f;(void)e;fake_launches++;fake_value=*(unsigned*)a[1];return fake_call("driver")?CUDA_ERROR_INVALID_VALUE:CUDA_SUCCESS;}
cudaError_t CUDARTAPI cudaLaunchKernelExC(const cudaLaunchConfig_t*c,const void*f,void**a){fake_launches++;fake_value=*(unsigned*)a[1];fake_runtime_config_valid=fake_library_ready&&f==(void*)11&&c->gridDim.x==1&&c->gridDim.y==1&&c->gridDim.z==1&&c->blockDim.x==32&&c->blockDim.y==1&&c->blockDim.z==1&&c->stream==(cudaStream_t)3&&c->dynamicSmemBytes==0&&c->numAttrs==0;return fake_call("runtime")?cudaErrorInvalidValue:cudaSuccess;}
CUresult CUDAAPI cuStreamEndCapture(CUstream s,CUgraph*g){(void)s;if(fake_call("end"))return CUDA_ERROR_INVALID_VALUE;*g=(CUgraph)7;return CUDA_SUCCESS;}


CUresult CUDAAPI cuMemsetD8Async(CUdeviceptr p,unsigned char value,size_t n,CUstream stream){fake_memset_valid=p==321&&value==0x21&&n==4&&stream==(CUstream)3;return fake_call("memset")?CUDA_ERROR_INVALID_VALUE:CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphGetNodes(CUgraph graph,CUgraphNode*nodes,size_t*n){(void)graph;if(fake_call("nodes"))return CUDA_ERROR_INVALID_VALUE;nodes[0]=(CUgraphNode)100;nodes[1]=(CUgraphNode)101;*n=!strcmp(fake_fail,"count")?3u:2u;return CUDA_SUCCESS;}
CUresult CUDAAPI cuGraphNodeGetType(CUgraphNode node,CUgraphNodeType*type){if(fake_call("type"))return CUDA_ERROR_INVALID_VALUE;*type=(uintptr_t)node==100?CU_GRAPH_NODE_TYPE_KERNEL:!strcmp(fake_fail,"duplicate")?CU_GRAPH_NODE_TYPE_KERNEL:!strcmp(fake_fail,"unknown")?CU_GRAPH_NODE_TYPE_EMPTY:CU_GRAPH_NODE_TYPE_MEMSET;return CUDA_SUCCESS;}

int main(int argc,char**argv){
 if(argc<2)return 64;

 if(!strcmp(argv[1],"memset_route")){printf("{\"new\":%d,\"bad\":%d}\n",route_supported("captured_memset_kernel"),route_supported("captured_memset"));return 0;}
 if(!strcmp(argv[1],"memset_source")){
  if(argc>2)fake_fail=argv[2];
  CUlaunchConfig c={0};c.gridDimX=c.gridDimY=c.gridDimZ=1;c.blockDimX=32;c.blockDimY=c.blockDimZ=1;c.hStream=(CUstream)3;CUgraph graph=NULL;CUdeviceptr destination=123;unsigned value=33;void*args[]={&destination,&value};int ok=captured_memset_source((CUstream)3,&c,(CUfunction)1,args,321,&graph);
  printf("{\"ok\":%d,\"errors\":%u,\"memset_valid\":%u,\"kernel_launches\":%u,\"kernel_value\":%u,\"graph\":%u,\"order\":[",ok,atomic_load(&state.errors),fake_memset_valid,fake_launches,fake_value,(unsigned)(uintptr_t)graph);for(unsigned i=0;i<fake_order_count;i++)printf("%s\"%s\"",i?",":"",fake_order[i]);printf("]}\n");return 0;
 }
 if(!strcmp(argv[1],"query_mixed")){
  if(argc>2)fake_fail=argv[2];
  int ok=query_source_nodes((CUgraph)7,1);printf("{\"ok\":%d,\"errors\":%u,\"queries\":[",ok,atomic_load(&state.errors));for(unsigned i=0;i<state.node_query_count;i++)printf("%s{\"type\":%u,\"result\":%d,\"graph\":%u,\"node\":%llu}",i?",":"",state.queries[i].type,state.queries[i].status,state.queries[i].graph,(unsigned long long)state.queries[i].node);printf("]}\n");return 0;
 }
 if(!strcmp(argv[1],"memset_callbacks")){
  cuMemsetD8Async_params p={0};p.dstDevice=321;p.uc=0x21;p.N=4;p.hStream=(CUstream)3;CUresult result=CUDA_SUCCESS;CUpti_CallbackData d={0};d.callbackSite=CUPTI_API_ENTER;d.functionParams=&p;d.functionReturnValue=&result;d.context=(CUcontext)1;d.contextUid=9;d.correlationId=88;phase(3);callback(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuMemsetD8Async,&d);d.callbackSite=CUPTI_API_EXIT;callback(NULL,CUPTI_CB_DOMAIN_DRIVER_API,CUPTI_DRIVER_TRACE_CBID_cuMemsetD8Async,&d);printf("{\"errors\":%u,\"callbacks\":[",atomic_load(&state.errors));for(unsigned i=0;i<state.callbacks_count;i++){Callback*x=&state.callbacks[i];printf("%s{\"cbid\":%u,\"site\":%u,\"stream\":%u,\"context\":%u,\"correlation\":%u,\"has_config\":%d,\"has_result\":%d,\"result\":%d}",i?",":"",x->cbid,x->site,x->stream,x->context,x->correlation,x->has_config,x->has_result,x->result);}printf("]}\n");return 0;
 }


 if(!strcmp(argv[1],"routes")){printf("{\"paired\":%d,\"driver\":%d,\"runtime\":%d,\"invalid\":%d,\"null\":%d}\n",route_supported("paired"),route_supported("captured_driver"),route_supported("captured_runtime"),route_supported("capture_runtime"),route_supported(NULL));return 0;}
 if(!strcmp(argv[1],"capture_runtime")||!strcmp(argv[1],"capture_driver")){
  if(argc>2)fake_fail=argv[2];
  CUlaunchConfig c={0};c.gridDimX=c.gridDimY=c.gridDimZ=1;c.blockDimX=32;c.blockDimY=c.blockDimZ=1;c.hStream=(CUstream)3;CUgraph graph=NULL;cudaLibrary_t library=NULL;CUdeviceptr destination=123;unsigned value=33;void*arguments[]={&destination,&value};int runtime=!strcmp(argv[1],"capture_runtime");int ok=captured_source(runtime,(CUstream)3,&c,(CUfunction)1,arguments,&graph,&library);
  printf("{\"ok\":%d,\"errors\":%u,\"launches\":%u,\"value\":%u,\"runtime_config_valid\":%u,\"phase\":%u,\"graph\":%u,\"order\":[",ok,atomic_load(&state.errors),fake_launches,fake_value,fake_runtime_config_valid,state.phase,(unsigned)(uintptr_t)graph);for(unsigned i=0;i<fake_order_count;i++)printf("%s\"%s\"",i?",":"",fake_order[i]);printf("],\"operations\":[");for(unsigned i=0;i<state.call_count;i++)printf("%s{\"operation\":\"%s\",\"result\":%d}",i?",":"",state.calls[i].operation,state.calls[i].status);printf("]}\n");return 0;
 }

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
class NativeControlV5CPU(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='tulshe-native-control-helpers-');d=Path(cls.tmp.name);cls.binary=d/'helpers';c=d/'helpers.c';c.write_text(HARNESS.replace('@SOURCE@',str(HERE/'native_control_v5.c')))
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
 def test_memset_route_is_explicit(self):self.assertEqual(self.fixture('memset_route'),{'new':1,'bad':0})
 def test_memset_and_kernel_target_separate_owned_scalars(self):
  r=self.fixture('memset_source');self.assertEqual((r['ok'],r['errors'],r['memset_valid'],r['kernel_launches'],r['kernel_value'],r['graph']),(1,0,1,1,33,7));self.assertEqual(r['order'],['begin','memset','driver','end'])
 def test_memset_source_stops_at_each_failed_API(self):
  order=['begin','memset','driver','end']
  for i,failed in enumerate(order):
   with self.subTest(failed=failed):
    r=self.fixture('memset_source',failed);self.assertEqual(r['ok'],0);self.assertGreater(r['errors'],0);self.assertEqual(r['graph'],0);self.assertEqual(r['order'],order[:i+1])
 def test_postcapture_queries_establish_both_types_without_created_guess(self):
  r=self.fixture('query_mixed');self.assertEqual((r['ok'],r['errors']),(1,0));self.assertEqual(r['queries'],[{'type':0,'result':0,'graph':7,'node':100},{'type':2,'result':0,'graph':7,'node':101}])
 def test_bad_query_count_type_and_return_refuse(self):
  for failed in ('nodes','count','type','duplicate','unknown'):
   with self.subTest(failed=failed):
    r=self.fixture('query_mixed',failed);self.assertEqual(r['ok'],0);self.assertGreater(r['errors'],0)
 def test_memset_callback_stream_is_retained_without_kernel_config(self):
  r=self.fixture('memset_callbacks');self.assertEqual(r['errors'],0);self.assertEqual([x['site']for x in r['callbacks']],[0,1]);self.assertTrue(all(x['cbid']==216 and x['stream']==3 and x['context']==9 and x['correlation']==88 and x['has_config']==0 for x in r['callbacks']));self.assertEqual((r['callbacks'][0]['has_result'],r['callbacks'][1]['has_result'],r['callbacks'][1]['result']),(0,1,0))
 def test_exact_new_route_preserves_original_routes(self):self.assertEqual(self.fixture('routes'),{'paired':1,'driver':1,'runtime':1,'invalid':0,'null':0})
 def test_runtime_source_loads_before_capture_and_preserves_zero_config(self):
  r=self.fixture('capture_runtime');self.assertEqual((r['ok'],r['errors'],r['launches'],r['value'],r['runtime_config_valid'],r['phase'],r['graph']),(1,0,1,33,1,3,7));self.assertEqual(r['order'],['load','kernel','begin','runtime','end']);self.assertEqual([x['operation']for x in r['operations']],['RUNTIME_LIBRARY_LOAD','RUNTIME_LIBRARY_KERNEL','DRIVER_CAPTURE_BEGIN','RUNTIME_CAPTURED_EXTENDED_LAUNCH','DRIVER_CAPTURE_END']);self.assertTrue(all(x['result']==0 for x in r['operations']))
 def test_original_driver_capture_has_no_runtime_library_or_launch(self):
  r=self.fixture('capture_driver');self.assertEqual((r['ok'],r['errors'],r['launches'],r['value'],r['graph']),(1,0,1,33,7));self.assertEqual(r['order'],['begin','driver','end']);self.assertEqual([x['operation']for x in r['operations']],['DRIVER_CAPTURE_BEGIN','DRIVER_CAPTURED_EXTENDED_LAUNCH','DRIVER_CAPTURE_END'])
 def test_capture_helper_stops_at_actual_failed_return(self):
  for route,order in [('capture_runtime',['load','kernel','begin','runtime','end']),('capture_driver',['begin','driver','end'])]:
   for i,failed in enumerate(order):
    with self.subTest(route=route,failed=failed):
     r=self.fixture(route,failed);self.assertEqual(r['ok'],0);self.assertGreater(r['errors'],0);self.assertEqual(r['graph'],0);self.assertEqual(r['order'],order[:i+1]);self.assertNotEqual(r['operations'][-1]['result'],0)
 def test_native_source_retains_explicit_placement_optin_and_documented_runtime(self):
  s=(HERE/'native_control_v5.c').read_text();self.assertIn('getpid()!=1',s);self.assertIn('TULSHE_EXTENDED_CALIBRATION_GPU0',s);self.assertIn('cudaLibraryGetKernel(&runtime_kernel',s);self.assertIn('(const void*)runtime_kernel',s);self.assertNotIn('cuDevicePrimaryCtxReset',s);self.assertIn('CUPTI_ACTIVITY_KIND_INTERNAL_LAUNCH_API',s);self.assertIn('atomic_fetch_add(&state.errors,1)',s)
if __name__=='__main__':unittest.main()
