#define _GNU_SOURCE
#include "collector.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Fixed Driver-only mixed graph. Root retains the device EX OFD; this process
 * checks its private marker files without taking a competing flock. */
static volatile sig_atomic_t interrupted;
static void interrupt_control(int number){(void)number;interrupted=1;}
static const char ptx[]=
 ".version 7.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry tick(.param .u64 counter,.param .u32 cycles){\n"
 ".reg .pred %p; .reg .b32 %r<3>; .reg .b64 %rd<5>;\n"
 "ld.param.u64 %rd0,[counter]; atom.global.add.u32 %r0,[%rd0],1;\n"
 "mov.u64 %rd1,%clock64; ld.param.u32 %r1,[cycles]; cvt.u64.u32 %rd2,%r1; add.u64 %rd3,%rd1,%rd2;\n"
 "L: mov.u64 %rd4,%clock64; setp.lt.u64 %p,%rd4,%rd3; @%p bra L; ret; }\n";
static int failed;
static int cuda_ok(CUresult value,const char*operation){
 if(value==CUDA_SUCCESS)return 1;
 failed=1;capture_cuda_error(operation,(int)value);return 0;
}
static int setup_ok(CUresult value,const char*operation){
 int recorded=capture_driver_result(operation,(int)value);
 if(!recorded||value!=CUDA_SUCCESS)failed=1;
 return recorded&&value==CUDA_SUCCESS;
}
static int reject(const char*code){failed=1;capture_error(code);return 0;}
static int uuid_valid(const char*u){
 if(!u||strlen(u)!=40||strncmp(u,"GPU-",4))return 0;
 for(unsigned i=4;i<40;i++)if(i==12||i==17||i==22||i==27){if(u[i]!='-')return 0;}else if(!((u[i]>='0'&&u[i]<='9')||(u[i]>='a'&&u[i]<='f')))return 0;
 return 1;
}
static int uuid_text(char out[41],const CUuuid*u){
 const unsigned char*b=(const unsigned char*)u->bytes;
 return snprintf(out,41,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15])==40;
}
static int same_file(const struct stat*a,const struct stat*b){
 return a->st_dev==b->st_dev&&a->st_ino==b->st_ino&&a->st_uid==b->st_uid&&a->st_mode==b->st_mode&&a->st_nlink==b->st_nlink&&a->st_size==b->st_size;
}
static int private_file(const char*path){
 char canonical[PATH_MAX];struct stat before,opened,linked;
 if(!realpath(path,canonical)||strcmp(canonical,path)||lstat(path,&before)||!S_ISREG(before.st_mode)||before.st_uid!=getuid()||(before.st_mode&0777)!=0600||before.st_nlink!=1)return 0;
 int fd=open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);if(fd<0)return 0;
 int good=!fstat(fd,&opened)&&!lstat(path,&linked)&&same_file(&before,&opened)&&same_file(&opened,&linked);
 if(close(fd))good=0;
 return good;
}
static int custody_files(void){
#ifdef REQUEST_MIXED_CPU_TEST
 const char*root=getenv("REQUEST_MIXED_CPU_SHARED");char lock[PATH_MAX],poison[PATH_MAX];
 if(!root||strlen(root)>PATH_MAX-32||snprintf(lock,sizeof(lock),"%s/gpu0.lock",root)<0||snprintf(poison,sizeof(poison),"%s/gpu0.lock.poison",root)<0)return 0;
 return private_file(lock)&&private_file(poison);
#else
 return private_file("/shared/gpu0.lock")&&private_file("/shared/gpu0.lock.poison");
#endif
}
struct Output{int directory,fd;FILE*stream;char parent[PATH_MAX],name[160],pending[176];struct stat parent_stat,file_stat;};
static int parent_unchanged(struct Output*o){
 char actual[PATH_MAX];struct stat opened,linked;
 return realpath(o->parent,actual)&&!strcmp(actual,o->parent)&&!fstat(o->directory,&opened)&&!lstat(o->parent,&linked)&&
  o->parent_stat.st_dev==opened.st_dev&&o->parent_stat.st_ino==opened.st_ino&&o->parent_stat.st_uid==opened.st_uid&&o->parent_stat.st_mode==opened.st_mode&&
  opened.st_dev==linked.st_dev&&opened.st_ino==linked.st_ino&&opened.st_uid==linked.st_uid&&opened.st_mode==linked.st_mode;
}
static int output_open(struct Output*o,const char*path){
 memset(o,0,sizeof(*o));o->directory=o->fd=-1;
 if(!path||path[0]!='/'||strlen(path)>=PATH_MAX)return 0;
 char full[PATH_MAX];strcpy(full,path);char*slash=strrchr(full,'/');if(!slash||!slash[1]||strlen(slash+1)>=sizeof(o->name))return 0;
 strcpy(o->name,slash+1);*slash=0;if(!full[0]||!realpath(full,o->parent)||strcmp(full,o->parent))return 0;
 if(lstat(o->parent,&o->parent_stat)||!S_ISDIR(o->parent_stat.st_mode)||o->parent_stat.st_uid!=getuid()||(o->parent_stat.st_mode&0777)!=0700)return 0;
 o->directory=open(o->parent,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);if(o->directory<0||!parent_unchanged(o))return 0;
 struct stat existing;errno=0;if(!fstatat(o->directory,o->name,&existing,AT_SYMLINK_NOFOLLOW)||errno!=ENOENT)return 0;
 if(snprintf(o->pending,sizeof(o->pending),"%s.pending",o->name)<0)return 0;
 o->fd=openat(o->directory,o->pending,O_RDWR|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(o->fd<0)return 0;
 if(fstat(o->fd,&o->file_stat)||!S_ISREG(o->file_stat.st_mode)||o->file_stat.st_uid!=getuid()||(o->file_stat.st_mode&0777)!=0600||o->file_stat.st_nlink!=1||fsync(o->directory)||!parent_unchanged(o))return 0;
 o->stream=fdopen(o->fd,"w");return o->stream!=NULL;
}
static int output_publish(struct Output*o){
 struct stat pending,output,opened;
 if(!parent_unchanged(o)||fflush(o->stream)||fsync(o->fd)||fstat(o->fd,&opened)||!S_ISREG(opened.st_mode)||opened.st_uid!=getuid()||(opened.st_mode&0777)!=0600||opened.st_nlink!=1||
  fstatat(o->directory,o->pending,&pending,AT_SYMLINK_NOFOLLOW)||!same_file(&opened,&pending)||opened.st_dev!=o->file_stat.st_dev||opened.st_ino!=o->file_stat.st_ino)return 0;
 if(linkat(o->directory,o->pending,o->directory,o->name,0)||fsync(o->directory)||!parent_unchanged(o))return 0;
 if(fstat(o->fd,&opened)||opened.st_nlink!=2||fstatat(o->directory,o->name,&output,AT_SYMLINK_NOFOLLOW)||fstatat(o->directory,o->pending,&pending,AT_SYMLINK_NOFOLLOW)||!same_file(&opened,&output)||!same_file(&opened,&pending))return 0;
 if(unlinkat(o->directory,o->pending,0)||fsync(o->directory)||!parent_unchanged(o)||fstat(o->fd,&opened)||opened.st_nlink!=1||fstatat(o->directory,o->name,&output,AT_SYMLINK_NOFOLLOW)||!same_file(&opened,&output))return 0;
 return 1;
}
static int output_close(struct Output*o){int good=1;if(o->stream){if(fclose(o->stream))good=0;}else if(o->fd>=0&&close(o->fd))good=0;if(o->directory>=0&&close(o->directory))good=0;return good;}
int main(int argc,char**argv){
 umask(0077);
 const char*opt=getenv("TULSHE_MIXED_GRAPH_EXECUTE"),*logical=getenv("CUDA_VISIBLE_DEVICES"),*physical=getenv("NVIDIA_VISIBLE_DEVICES");
 if(argc!=7||strcmp(argv[1],"--mode")||strcmp(argv[2],"mixed_source_graph_gpu0")||strcmp(argv[3],"--gpu0-uuid")||strcmp(argv[5],"--output")||!uuid_valid(argv[4])||
  !opt||strcmp(opt,"GPU0_ONLY")||!logical||strcmp(logical,"0")||!physical||(strcmp(physical,"void")&&strcmp(physical,argv[4])))return 64;
 if(!custody_files())return 65;
 struct Output output;if(!output_open(&output,argv[6])){output_close(&output);return 66;}
 struct sigaction action={0};action.sa_handler=interrupt_control;sigemptyset(&action.sa_mask);
 if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL)){output_close(&output);return 67;}alarm(180);
 CUcontext context=NULL;CUmodule module=NULL;CUfunction function=NULL;CUdeviceptr a=0,b=0;CUstream stream=NULL;CUgraph graph=NULL;CUgraphExec executable=NULL;int captured=0,passed=0;
 if(!capture_start("mixed_source_graph_gpu0")){failed=1;goto done;}
 capture_first_cuda();
 CUdevice device;CUuuid uuid;char actual[41],name[256];int count=0,version=0,major=0,minor=0;
 if(!setup_ok(cuInit(0),"DRIVER_INIT_ERROR")||!setup_ok(cuDriverGetVersion(&version),"DRIVER_VERSION_ERROR")||!setup_ok(cuDeviceGetCount(&count),"DRIVER_DEVICE_COUNT_ERROR")||count!=1||
  !setup_ok(cuDeviceGet(&device,0),"DRIVER_DEVICE_ERROR")||!setup_ok(cuDeviceGetName(name,sizeof(name),device),"DRIVER_DEVICE_NAME_ERROR")||!strstr(name,"A100")||
  !setup_ok(cuDeviceGetAttribute(&major,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR,device),"DRIVER_COMPUTE_MAJOR_ERROR")||
  !setup_ok(cuDeviceGetAttribute(&minor,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR,device),"DRIVER_COMPUTE_MINOR_ERROR")||major!=8||minor!=0||
  !setup_ok(cuDeviceGetUuid_v2(&uuid,device),"DRIVER_UUID_ERROR")||!uuid_text(actual,&uuid)||strcmp(actual,argv[4])){reject("EXACT_ONE_A100_GPU4_REQUIRED");goto done;}
 capture_hardware(actual,version,major,minor);
 unsigned zero=0,cycles=100000,observed_a=0,observed_b=0;
 if(!cuda_ok(cuCtxCreate(&context,0,device),"CONTEXT_CREATE")||!cuda_ok(cuMemAlloc(&a,sizeof(zero)),"ALLOCATE_A")||!cuda_ok(cuMemAlloc(&b,sizeof(zero)),"ALLOCATE_B")||
  !cuda_ok(cuMemcpyHtoD(a,&zero,sizeof(zero)),"INITIALIZE_A")||!cuda_ok(cuMemcpyHtoD(b,&zero,sizeof(zero)),"INITIALIZE_B")||
  !cuda_ok(cuModuleLoadData(&module,ptx),"MODULE_LOAD")||!cuda_ok(cuModuleGetFunction(&function,module,"tick"),"FUNCTION_LOAD")||!cuda_ok(cuStreamCreate(&stream,CU_STREAM_NON_BLOCKING),"STREAM_CREATE"))goto done;
 void*parameters_a[]={&a,&cycles};void*parameters_b[]={&b,&cycles};
 if(!cuda_ok(cuStreamBeginCapture(stream,CU_STREAM_CAPTURE_MODE_GLOBAL),"CAPTURE_BEGIN"))goto done;
 captured=1;
 if(!cuda_ok(cuLaunchKernel(function,1,1,1,1,1,1,0,stream,parameters_a,NULL),"CAPTURE_KERNEL_A")||
  !cuda_ok(cuMemcpyDtoDAsync(b,a,sizeof(zero),stream),"CAPTURE_COPY_A_TO_B")||
  !cuda_ok(cuLaunchKernel(function,1,1,1,1,1,1,0,stream,parameters_b,NULL),"CAPTURE_KERNEL_B")||
  !cuda_ok(cuStreamEndCapture(stream,&graph),"CAPTURE_END"))goto done;
 captured=0;
 CUgraphNode nodes[4],from[3],to[3],kernel_a=NULL,copy=NULL,kernel_b=NULL;size_t number=4,edges=3;
 if(!cuda_ok(cuGraphGetNodes(graph,nodes,&number),"GRAPH_NODES")||number!=3){reject("EXACT_TWO_KERNEL_ONE_COPY_NODE_SET_REQUIRED");goto done;}
 unsigned kernels=0,copies=0;
 for(size_t i=0;i<number;i++){
  CUgraphNodeType type;if(!cuda_ok(cuGraphNodeGetType(nodes[i],&type),"GRAPH_NODE_TYPE"))goto done;
  if(type==CU_GRAPH_NODE_TYPE_KERNEL)kernels++;else if(type==CU_GRAPH_NODE_TYPE_MEMCPY){copies++;copy=nodes[i];}else{reject("UNSUPPORTED_GRAPH_NODE_TYPE");goto done;}
 }
 if(kernels!=2||copies!=1||!cuda_ok(cuGraphGetEdges(graph,from,to,&edges),"GRAPH_EDGES")||edges!=2){reject("EXACT_MIXED_LINEAR_GRAPH_REQUIRED");goto done;}
 for(size_t i=0;i<edges;i++){if(to[i]==copy)kernel_a=from[i];if(from[i]==copy)kernel_b=to[i];}
 if(!kernel_a||!kernel_b||kernel_a==kernel_b){reject("EXACT_KERNEL_COPY_KERNEL_DEPENDENCIES_REQUIRED");goto done;}
 CUDA_MEMCPY3D copy_parameters={0};
 if(!cuda_ok(cuGraphMemcpyNodeGetParams(copy,&copy_parameters),"GRAPH_COPY_PARAMETERS")||copy_parameters.srcMemoryType!=CU_MEMORYTYPE_DEVICE||copy_parameters.dstMemoryType!=CU_MEMORYTYPE_DEVICE||
  copy_parameters.srcDevice!=a||copy_parameters.dstDevice!=b||copy_parameters.WidthInBytes!=sizeof(zero)||copy_parameters.Height!=1||copy_parameters.Depth!=1){reject("EXACT_FOUR_BYTE_A_TO_B_GRAPH_COPY_REQUIRED");goto done;}
 if(!cuda_ok(cuGraphInstantiateWithFlags(&executable,graph,CUDA_GRAPH_INSTANTIATE_FLAG_AUTO_FREE_ON_LAUNCH),"GRAPH_INSTANTIATE_AUTOFREE"))goto done;
 if(!capture_control_graph(graph,executable,kernel_a,copy,kernel_b)){reject("MIXED_GRAPH_REGISTRATION_FAILED");goto done;}
 for(unsigned i=0;i<4;i++){
  if(interrupted){reject("CONTROL_INTERRUPTED");goto done;}
  /* Query only the three owned source handles registered above, from main.
   * Each replay receives a fresh source snapshot; opaque resource observations
   * and historical executable clone identities are not queryable handles. */
  if(!capture_query_live_nodes()){reject("LIVE_GRAPH_NODE_QUERY_FAILED");goto done;}
  if(interrupted){reject("CONTROL_INTERRUPTED");goto done;}
  if(!cuda_ok(cuGraphLaunch(executable,stream),"GRAPH_REPLAY"))goto done;
 }
 if(!cuda_ok(cuStreamSynchronize(stream),"REPLAY_STREAM_SYNCHRONIZE")||!cuda_ok(cuMemcpyDtoH(&observed_a,a,sizeof(observed_a)),"FINAL_READBACK_A")||!cuda_ok(cuMemcpyDtoH(&observed_b,b,sizeof(observed_b)),"FINAL_READBACK_B"))goto done;
 if(!capture_counters(observed_a,observed_b)||observed_a!=4||observed_b!=5)reject("EXACT_MIXED_GRAPH_READBACKS_REQUIRED");
done:
 if(captured){CUgraph abandoned=NULL;if(cuda_ok(cuStreamEndCapture(stream,&abandoned),"FAILED_CAPTURE_END")&&abandoned&&!graph)graph=abandoned;}
 if(context){
  if(executable)cuda_ok(cuGraphExecDestroy(executable),"GRAPH_EXEC_DESTROY");
  if(graph)cuda_ok(cuGraphDestroy(graph),"GRAPH_DESTROY");
  if(stream)cuda_ok(cuStreamDestroy(stream),"STREAM_DESTROY");
  if(module)cuda_ok(cuModuleUnload(module),"MODULE_UNLOAD");
  if(a)cuda_ok(cuMemFree(a),"FREE_A");
  if(b)cuda_ok(cuMemFree(b),"FREE_B");
  int synchronized=cuda_ok(cuCtxSynchronize(),"FINAL_CONTEXT_SYNCHRONIZE");capture_final_sync(synchronized);
  cuda_ok(cuCtxDestroy(context),"CONTEXT_DESTROY");
 }
 if(interrupted)reject("CONTROL_INTERRUPTED");
 if(!custody_files()||!parent_unchanged(&output))reject("CONTROL_CUSTODY_CHANGED");
 passed=capture_finish()&&!failed;
 action.sa_handler=SIG_DFL;
 if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL))passed=0;
 alarm(0);if(interrupted)passed=0;
 if(!capture_write(output.stream)||!output_publish(&output))passed=0;
 if(!output_close(&output))passed=0;
 return passed?0:1;
}
