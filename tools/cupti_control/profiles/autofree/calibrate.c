#define _GNU_SOURCE
#include "collector.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

/* This executable is deliberately never run by the source/build agent.
 * Root must bind only physical GPU4, provide its exact UUID, pre-existing
 * private lock/fence and a fresh private output file. No model is loaded. */
static volatile sig_atomic_t interrupted;
static void interrupted_signal(int number){(void)number;interrupted=1;}
#define DECL(name,...) CUresult (CUDAAPI *name)(__VA_ARGS__)
static struct {
 DECL(init,unsigned);DECL(version,int*);DECL(count,int*);DECL(device,CUdevice*,int);DECL(uuid,CUuuid*,CUdevice);
 DECL(attribute,int*,CUdevice_attribute,CUdevice);DECL(create,CUcontext*,unsigned,CUdevice);DECL(destroy,CUcontext);
 DECL(allocate,CUdeviceptr*,size_t);DECL(free,CUdeviceptr);DECL(zero,CUdeviceptr,unsigned,size_t);DECL(copy,void*,CUdeviceptr,size_t);
 DECL(module,CUmodule*,const void*);DECL(function,CUfunction*,CUmodule,const char*);DECL(unload,CUmodule);
 DECL(launch,CUfunction,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,CUstream,void**,void**);
 DECL(stream,CUstream*,unsigned);DECL(stream_destroy,CUstream);DECL(sync,void);
 DECL(graph,CUgraph*,unsigned);DECL(node,CUgraphNode*,CUgraph,const CUgraphNode*,size_t,const CUDA_KERNEL_NODE_PARAMS*);
 DECL(instantiate,CUgraphExec*,CUgraph,unsigned long long);DECL(graph_destroy,CUgraph);DECL(exec_destroy,CUgraphExec);DECL(replay,CUgraphExec,CUstream);
 DECL(begin,CUstream,CUstreamCaptureMode);DECL(end,CUstream,CUgraph*);DECL(nodes,CUgraph,CUgraphNode*,size_t*);DECL(node_type,CUgraphNode,CUgraphNodeType*);
} driver;
#undef DECL
static const char ptx[]=
 ".version 7.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry tick(.param .u64 counter,.param .u32 cycles){\n"
 ".reg .pred %p; .reg .b32 %r<3>; .reg .b64 %rd<5>;\n"
 "ld.param.u64 %rd0,[counter]; atom.global.add.u32 %r0,[%rd0],1;\n"
 "mov.u64 %rd1,%clock64; ld.param.u32 %r1,[cycles]; cvt.u64.u32 %rd2,%r1; add.u64 %rd3,%rd1,%rd2;\n"
 "L: mov.u64 %rd4,%clock64; setp.lt.u64 %p,%rd4,%rd3; @%p bra L; ret; }\n";
static int cuda(CUresult result){if(result!=CUDA_SUCCESS){capture_cuda_error("CUDA",(int)result);return 0;}return 1;}
static int load_driver(void **library){
 *library=dlopen("libcuda.so.1",RTLD_NOW|RTLD_LOCAL);if(!*library){capture_error("CUDA_DRIVER_LIBRARY_UNAVAILABLE");return 0;}
#define LOAD(field,symbol) do{*(void **)(&driver.field)=dlsym(*library,symbol);if(!driver.field){capture_error("CUDA_DRIVER_SYMBOL_UNAVAILABLE");return 0;}}while(0)
 LOAD(init,"cuInit");LOAD(version,"cuDriverGetVersion");LOAD(count,"cuDeviceGetCount");LOAD(device,"cuDeviceGet");LOAD(uuid,"cuDeviceGetUuid_v2");
 LOAD(attribute,"cuDeviceGetAttribute");LOAD(create,"cuCtxCreate_v2");LOAD(destroy,"cuCtxDestroy_v2");LOAD(allocate,"cuMemAlloc_v2");LOAD(free,"cuMemFree_v2");LOAD(zero,"cuMemsetD32_v2");LOAD(copy,"cuMemcpyDtoH_v2");
 LOAD(module,"cuModuleLoadData");LOAD(function,"cuModuleGetFunction");LOAD(unload,"cuModuleUnload");LOAD(launch,"cuLaunchKernel");LOAD(stream,"cuStreamCreate");LOAD(stream_destroy,"cuStreamDestroy_v2");LOAD(sync,"cuCtxSynchronize");
 LOAD(graph,"cuGraphCreate");LOAD(node,"cuGraphAddKernelNode");LOAD(instantiate,"cuGraphInstantiateWithFlags");LOAD(graph_destroy,"cuGraphDestroy");LOAD(exec_destroy,"cuGraphExecDestroy");LOAD(replay,"cuGraphLaunch");
 LOAD(begin,"cuStreamBeginCapture_v2");LOAD(end,"cuStreamEndCapture");LOAD(nodes,"cuGraphGetNodes");LOAD(node_type,"cuGraphNodeGetType");
#undef LOAD
 return 1;
}
static int uuid_format(char out[41],const CUuuid *u){const unsigned char*b=(const unsigned char*)u->bytes;return snprintf(out,41,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15])==40;}
static int uuid_valid(const char *u){if(strlen(u)!=40||strncmp(u,"GPU-",4))return 0;for(unsigned i=4;i<40;i++){if(i==12||i==17||i==22||i==27){if(u[i]!='-')return 0;}else if(!((u[i]>='0'&&u[i]<='9')||(u[i]>='a'&&u[i]<='f')))return 0;}return 1;}
static int private_regular(int fd){struct stat s;return fstat(fd,&s)==0&&S_ISREG(s.st_mode)&&s.st_uid==geteuid()&&s.st_nlink==1&&(s.st_mode&0777)==0600;}
static int private_parent(const char *filename){char buffer[4096],resolved[4096];if(strlen(filename)>=sizeof(buffer)||filename[0]!='/')return -1;strcpy(buffer,filename);char *slash=strrchr(buffer,'/');if(!slash||!slash[1]||strstr(filename,"/../")||strstr(filename,"/./"))return -1;*slash='\0';if(!realpath(buffer,resolved)||strcmp(buffer,resolved))return -1;int fd=open(buffer,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);struct stat s;if(fd<0)return -1;if(fstat(fd,&s)||!S_ISDIR(s.st_mode)||s.st_uid!=geteuid()||(s.st_mode&0777)!=0700){close(fd);return -1;}return fd;}
int main(int argc,char **argv){
 umask(0077);
 if(argc!=7||strcmp(argv[1],"--mode")||strcmp(argv[3],"--gpu4-uuid")||strcmp(argv[5],"--output")||!getenv("TULSHE_CUPTI_CALIBRATION_EXECUTE")||strcmp(getenv("TULSHE_CUPTI_CALIBRATION_EXECUTE"),"GPU4_ONLY")||!uuid_valid(argv[4]))return 64;
 if(strcmp(argv[2],"captured_graph"))return 64;
 const char *mode=argv[2];unsigned expected=0;
 if(!strcmp(mode,"eager"))expected=16;else if(!strcmp(mode,"multistream")||!strcmp(mode,"drop"))expected=32;else if(!strcmp(mode,"explicit_graph")||!strcmp(mode,"captured_graph"))expected=12;else if(!strcmp(mode,"tail"))expected=1;else if(strcmp(mode,"subscriber_conflict"))return 64;
 int directory=private_parent(argv[6]);if(directory<0)return 65;
 const char *basename=strrchr(argv[6],'/')+1;char pending[256];struct stat previous;
 int length=snprintf(pending,sizeof(pending),"%s.pending",basename);
 if(length<0||(size_t)length>=sizeof(pending)||fstatat(directory,basename,&previous,AT_SYMLINK_NOFOLLOW)==0||errno!=ENOENT){close(directory);return 65;}
 int output_fd=openat(directory,pending,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(output_fd<0||!private_regular(output_fd)){close(directory);return 65;}
 if(fsync(directory)){close(output_fd);close(directory);return 65;}
 FILE *output=fdopen(output_fd,"w");if(!output){close(output_fd);close(directory);return 65;}
 int lock=open("/shared/gpu4.lock",O_RDWR|O_NOFOLLOW|O_CLOEXEC),fence=open("/shared/gpu4.lock.poison",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
 if(lock<0||fence<0||!private_regular(lock)||!private_regular(fence)||flock(lock,LOCK_EX|LOCK_NB)){fclose(output);close(directory);if(lock>=0)close(lock);if(fence>=0)close(fence);return 66;}close(fence);
 struct sigaction action={0};action.sa_handler=interrupted_signal;sigemptyset(&action.sa_mask);sigaction(SIGTERM,&action,NULL);sigaction(SIGINT,&action,NULL);sigaction(SIGALRM,&action,NULL);alarm(180);
 void *library=NULL;CUcontext context=NULL;CUmodule module=NULL;CUfunction function=NULL;CUdeviceptr counter=0;CUstream streams[4]={0};CUgraph graph=NULL;CUgraphExec executable=NULL;unsigned stream_count=0,host_counter=0,cycles=100000;int passed=0,drained=0;
 capture_hardware(argv[4],0,0,0);
 if(!capture_start(mode,expected,!strcmp(mode,"drop")))goto done;
 if(!strcmp(mode,"subscriber_conflict")){capture_conflict_probe();goto done;}
 if(!load_driver(&library))goto done;
 capture_first_cuda();
 CUdevice device;CUuuid uuid;char actual[41];int count=0,version=0,major=0,minor=0;
 if(!cuda(driver.init(0))||!cuda(driver.version(&version))||!cuda(driver.count(&count))||count!=1||!cuda(driver.device(&device,0))||!cuda(driver.uuid(&uuid,device))||!uuid_format(actual,&uuid)||strcmp(actual,argv[4])||!cuda(driver.attribute(&major,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR,device))||!cuda(driver.attribute(&minor,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR,device))||major!=8||minor!=0){capture_error("EXACT_ONE_A100_GPU4_REQUIRED");goto done;}
 capture_hardware(actual,version,major,minor);
 if(!cuda(driver.create(&context,0,device))||!cuda(driver.allocate(&counter,4))||!cuda(driver.zero(counter,0,1))||!cuda(driver.module(&module,ptx))||!cuda(driver.function(&function,module,"tick")))goto done;
 stream_count=!strcmp(mode,"multistream")?4:1;
 for(unsigned i=0;i<stream_count;i++)if(!cuda(driver.stream(&streams[i],CU_STREAM_NON_BLOCKING)))goto done;
 void *parameters[]={&counter,&cycles};
 if(!strcmp(mode,"explicit_graph")){
  if(!cuda(driver.graph(&graph,0)))goto done;
  CUgraphNode nodes[3];CUDA_KERNEL_NODE_PARAMS params={0};params.func=function;params.gridDimX=params.gridDimY=params.gridDimZ=params.blockDimX=params.blockDimY=params.blockDimZ=1;params.kernelParams=parameters;
  for(unsigned i=0;i<3;i++)if(!cuda(driver.node(&nodes[i],graph,i?&nodes[i-1]:NULL,i?1:0,&params)))goto done;
 } else if(!strcmp(mode,"captured_graph")){
  if(!cuda(driver.begin(streams[0],CU_STREAM_CAPTURE_MODE_GLOBAL)))goto done;
  for(unsigned i=0;i<3;i++)if(!cuda(driver.launch(function,1,1,1,1,1,1,0,streams[0],parameters,NULL)))goto done;
  if(!cuda(driver.end(streams[0],&graph)))goto done;
 }
 if(graph){
  CUgraphNode nodes[4];size_t number=4;if(!cuda(driver.nodes(graph,nodes,&number))||number!=3){capture_error("EXACT_GRAPH_NODES_REQUIRED");goto done;}
  for(unsigned i=0;i<3;i++){CUgraphNodeType type;if(!cuda(driver.node_type(nodes[i],&type))||type!=CU_GRAPH_NODE_TYPE_KERNEL){capture_error("EXACT_KERNEL_GRAPH_NODES_REQUIRED");goto done;}}
  if(!cuda(driver.instantiate(&executable,graph,CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH)))goto done;
  capture_graph(graph,executable,3);
  for(unsigned i=0;i<4;i++){if(interrupted){capture_error("CALIBRATION_INTERRUPTED");goto done;}if(!cuda(driver.replay(executable,streams[0])))goto done;}
 }else for(unsigned i=0;i<expected;i++){if(interrupted){capture_error("CALIBRATION_INTERRUPTED");goto done;}if(!cuda(driver.launch(function,1,1,1,1,1,1,0,streams[i%stream_count],parameters,NULL)))goto done;}
 if(!cuda(driver.sync())||!cuda(driver.copy(&host_counter,counter,4)))goto done;
 capture_counter(host_counter);
done:
 /* Cleanup CUDA objects before the terminal synchronization/collector flush.
  * An interrupted or failed context must never qualify merely because exit
  * released it. Root retains and reconciles the durable device fence. */
 if(executable&&!cuda(driver.exec_destroy(executable)))capture_error("GRAPH_EXEC_DRAIN_FAILED");
 if(graph&&!cuda(driver.graph_destroy(graph)))capture_error("GRAPH_DRAIN_FAILED");
 for(unsigned i=0;i<stream_count;i++)if(streams[i]&&!cuda(driver.stream_destroy(streams[i])))capture_error("STREAM_DRAIN_FAILED");
 if(module&&!cuda(driver.unload(module)))capture_error("MODULE_DRAIN_FAILED");
 if(counter&&!cuda(driver.free(counter)))capture_error("ALLOCATION_DRAIN_FAILED");
 if(context){drained=cuda(driver.sync());capture_final_sync(drained);if(!cuda(driver.destroy(context))){capture_error("CONTEXT_DRAIN_FAILED");drained=0;}}
 if(interrupted)capture_error("CALIBRATION_INTERRUPTED");
 passed=capture_finish();
 /* No handled signal may turn into a successful published verdict. Once CUDA
  * and the collector have drained, restore default termination semantics so
  * a later signal is also visible in root's required process-exit receipt. */
 action.sa_handler=SIG_DFL;
 if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL)){capture_error("SIGNAL_FINALIZATION_FAILED");passed=0;}
 alarm(0);if(interrupted){capture_error("CALIBRATION_INTERRUPTED");passed=0;}
 int written=capture_write(output);if(fsync(output_fd))written=0;if(fclose(output))written=0;
 if(written){if(linkat(directory,pending,directory,basename,0)||unlinkat(directory,pending,0)||fsync(directory))passed=0;}else passed=0;
 capture_cleanup();alarm(0);close(directory);close(lock);if(library)dlclose(library);return passed?0:1;
}
