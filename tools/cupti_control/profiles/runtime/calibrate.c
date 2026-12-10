#define _GNU_SOURCE
#include "collector.h"
#include <cuda_runtime_api.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

/* Literal PTX through the exact12.8 runtime library API. No NVCC, model,
 * provider, Python or torch is involved in these two finite controls. */
static const char ptx[]=
 ".version 7.0\n.target sm_80\n.address_size 64\n"
 ".visible .entry tick(.param .u64 counter,.param .u32 cycles){\n"
 ".reg .pred %p; .reg .b32 %r<3>; .reg .b64 %rd<5>;\n"
 "ld.param.u64 %rd0,[counter]; atom.global.add.u32 %r0,[%rd0],1;\n"
 "mov.u64 %rd1,%clock64; ld.param.u32 %r1,[cycles]; cvt.u64.u32 %rd2,%r1; add.u64 %rd3,%rd1,%rd2;\n"
 "L: mov.u64 %rd4,%clock64; setp.lt.u64 %p,%rd4,%rd3; @%p bra L; ret; }\n";
static volatile sig_atomic_t interrupted;
static void interrupted_signal(int value){(void)value;interrupted=1;}
static int runtime(cudaError_t result){if(result!=cudaSuccess){capture_cuda_error("RUNTIME",(int)result);return 0;}return 1;}
static int uuid_valid(const char*u){if(strlen(u)!=40||strncmp(u,"GPU-",4))return 0;for(unsigned n=4;n<40;n++){if(n==12||n==17||n==22||n==27){if(u[n]!='-')return 0;}else if(!((u[n]>='0'&&u[n]<='9')||(u[n]>='a'&&u[n]<='f')))return 0;}return 1;}
static void uuid_format(char out[41],const cudaUUID_t*u){const unsigned char*b=(const unsigned char*)u->bytes;snprintf(out,41,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15]);}
static int private_regular(int fd){struct stat s;return !fstat(fd,&s)&&S_ISREG(s.st_mode)&&s.st_uid==geteuid()&&s.st_nlink==1&&(s.st_mode&0777)==0600;}
static int private_parent(const char*name){char path[4096],resolved[4096];if(strlen(name)>=sizeof(path)||name[0]!='/')return-1;strcpy(path,name);char*slash=strrchr(path,'/');if(!slash||!slash[1])return-1;*slash=0;if(!realpath(path,resolved)||strcmp(path,resolved))return-1;int fd=open(path,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);struct stat s;if(fd<0)return-1;if(fstat(fd,&s)||!S_ISDIR(s.st_mode)||s.st_uid!=geteuid()||(s.st_mode&0777)!=0700){close(fd);return-1;}return fd;}
int main(int argc,char**argv){
 umask(0077);
 if(argc!=7||strcmp(argv[1],"--mode")||strcmp(argv[3],"--gpu4-uuid")||strcmp(argv[5],"--output")||!getenv("TULSHE_CUPTI_CALIBRATION_EXECUTE")||strcmp(getenv("TULSHE_CUPTI_CALIBRATION_EXECUTE"),"GPU4_ONLY")||!uuid_valid(argv[4]))return 64;
 const char*mode=argv[2];unsigned expected=!strcmp(mode,"eager")?16:!strcmp(mode,"captured_graph")?12:0;if(!expected)return 64;
 int directory=private_parent(argv[6]);if(directory<0)return 65;
 const char*basename=strrchr(argv[6],'/')+1;char pending[256];struct stat previous;int n=snprintf(pending,sizeof(pending),"%s.pending",basename);
 if(n<0||(size_t)n>=sizeof(pending)||!fstatat(directory,basename,&previous,AT_SYMLINK_NOFOLLOW)||errno!=ENOENT){close(directory);return 65;}
 int outfd=openat(directory,pending,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);if(outfd<0||!private_regular(outfd)||fsync(directory)){close(directory);return 65;}FILE*out=fdopen(outfd,"w");if(!out){close(outfd);close(directory);return 65;}
 int lock=open("/shared/gpu4.lock",O_RDWR|O_NOFOLLOW|O_CLOEXEC),fence=open("/shared/gpu4.lock.poison",O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
 if(lock<0||fence<0||!private_regular(lock)||!private_regular(fence)||flock(lock,LOCK_EX|LOCK_NB)){fclose(out);close(directory);if(lock>=0)close(lock);if(fence>=0)close(fence);return 66;}close(fence);
 struct sigaction action={0};action.sa_handler=interrupted_signal;sigemptyset(&action.sa_mask);sigaction(SIGTERM,&action,NULL);sigaction(SIGINT,&action,NULL);sigaction(SIGALRM,&action,NULL);alarm(180);
 cudaLibrary_t library=NULL;cudaKernel_t kernel=NULL;cudaStream_t stream=NULL;cudaGraph_t graph=NULL;cudaGraphExec_t executable=NULL;unsigned*device_counter=NULL;unsigned counter=0,cycles=100000;int active=0,synchronized=0,passed=0;
 capture_hardware(argv[4],0,0,0);if(!capture_start(mode,expected,0))goto done;capture_first_cuda();
 int count=0,driver_version=0,runtime_version=0;struct cudaDeviceProp properties;char actual[41];
 if(!runtime(cudaGetDeviceCount(&count))||count!=1||!runtime(cudaSetDevice(0))){capture_error("EXACT_ONE_GPU4_REQUIRED");goto done;}active=1;
 if(!runtime(cudaGetDeviceProperties(&properties,0))||!runtime(cudaDriverGetVersion(&driver_version))||!runtime(cudaRuntimeGetVersion(&runtime_version)))goto done;
 uuid_format(actual,&properties.uuid);capture_runtime_version(runtime_version);capture_hardware(actual,driver_version,properties.major,properties.minor);
 if(strcmp(actual,argv[4])||properties.major!=8||properties.minor!=0||!strstr(properties.name,"A100")||runtime_version!=12080){capture_error("EXACT_A100_RUNTIME_IDENTITY_REQUIRED");goto done;}
 if(!runtime(cudaMalloc((void**)&device_counter,sizeof(unsigned)))||!runtime(cudaMemset(device_counter,0,sizeof(unsigned)))||
    !runtime(cudaLibraryLoadData(&library,ptx,NULL,NULL,0,NULL,NULL,0))||!runtime(cudaLibraryGetKernel(&kernel,library,"tick"))||!runtime(cudaStreamCreateWithFlags(&stream,cudaStreamNonBlocking)))goto done;
 void*parameters[]={&device_counter,&cycles};dim3 one={1,1,1};
 if(!strcmp(mode,"captured_graph")){
  if(!runtime(cudaStreamBeginCapture(stream,cudaStreamCaptureModeGlobal)))goto done;
  for(unsigned i=0;i<3;i++)if(!runtime(cudaLaunchKernel((const void*)kernel,one,one,parameters,0,stream)))goto done;
  if(!runtime(cudaStreamEndCapture(stream,&graph))||!runtime(cudaGraphInstantiateWithFlags(&executable,graph,cudaGraphInstantiateFlagAutoFreeOnLaunch)))goto done;
  for(unsigned i=0;i<4;i++){if(interrupted){capture_error("CALIBRATION_INTERRUPTED");goto done;}if(!runtime(cudaGraphLaunch(executable,stream)))goto done;}
 }else for(unsigned i=0;i<16;i++){if(interrupted){capture_error("CALIBRATION_INTERRUPTED");goto done;}if(!runtime(cudaLaunchKernel((const void*)kernel,one,one,parameters,0,stream)))goto done;}
 if(!runtime(cudaDeviceSynchronize())||!runtime(cudaMemcpy(&counter,device_counter,sizeof(counter),cudaMemcpyDeviceToHost)))goto done;
 capture_counter(counter);
done:
 if(executable&&!runtime(cudaGraphExecDestroy(executable)))capture_error("GRAPH_EXEC_DRAIN_FAILED");
 if(graph&&!runtime(cudaGraphDestroy(graph)))capture_error("GRAPH_DRAIN_FAILED");
 if(stream&&!runtime(cudaStreamDestroy(stream)))capture_error("STREAM_DRAIN_FAILED");
 if(library&&!runtime(cudaLibraryUnload(library)))capture_error("LIBRARY_DRAIN_FAILED");
 if(device_counter&&!runtime(cudaFree(device_counter)))capture_error("ALLOCATION_DRAIN_FAILED");
 if(active){synchronized=runtime(cudaDeviceSynchronize());int released=runtime(cudaDeviceReset());if(!released)synchronized=0;capture_context_released(released);capture_final_sync(synchronized);}
 if(interrupted)capture_error("CALIBRATION_INTERRUPTED");
 passed=capture_finish();
 action.sa_handler=SIG_DFL;if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL)){capture_error("SIGNAL_FINALIZATION_FAILED");passed=0;}alarm(0);if(interrupted){capture_error("CALIBRATION_INTERRUPTED");passed=0;}
 int written=capture_write(out);if(fsync(outfd))written=0;if(fclose(out))written=0;if(written){if(linkat(directory,pending,directory,basename,0)||unlinkat(directory,pending,0)||fsync(directory))passed=0;}else passed=0;
 capture_cleanup();close(lock);close(directory);return passed?0:1;
}
