#define _GNU_SOURCE
#include "request_capture.h"
#include "lifecycle.h"
#include "collector.h"
#include "diagnostic.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
static struct {
 int attempted,armed,closing,closed,status,main_returned,retained,synchronized,reset,released,inactive,parent,fd;

 CUdevice device;
 CUcontext context;
 struct stat parent_identity;
 char directory[PATH_MAX],name[256],pending[272],expected_gpu_uuid[41];

} owner={.status=-1,.parent=-1,.fd=-1};

static volatile sig_atomic_t interrupted;

static void signal_seen(int value){interrupted=value;
 }
static int reject(unsigned code){request_capture_diagnostic_v1(REQUEST_DIAG_TECHNICAL_FAILURE,code,0,0);
 capture_error("NATIVE_ENTRY_OR_FINALIZER_ERROR");
 return 0;
 }
static int driver(CUresult status,const char*operation){return capture_driver_result(operation,(int)status);
 }
static int empty_or_absent(const char*key){const char*value=getenv(key);
 return!value||!*value;
 }
static int parent_unchanged(void){struct stat opened,linked;
 char canonical[PATH_MAX];
 return owner.parent>=0&&!fstat(owner.parent,&opened)&&!lstat(owner.directory,&linked)&&realpath(owner.directory,canonical)&&!strcmp(canonical,owner.directory)&&S_ISDIR(linked.st_mode)&&linked.st_uid==getuid()&&(linked.st_mode&0777)==0700&&opened.st_dev==owner.parent_identity.st_dev&&opened.st_ino==owner.parent_identity.st_ino&&linked.st_dev==opened.st_dev&&linked.st_ino==opened.st_ino;
 }
static int output_open(const char*path){
 char absolute[PATH_MAX],canonical[PATH_MAX];
 if(!path||path[0]!='/'||strlen(path)>=sizeof(absolute))return 0;
 strcpy(absolute,path);
 char*slash=strrchr(absolute,'/');
 if(!slash||slash==absolute||!slash[1]||strlen(slash+1)>240)return 0;

 strcpy(owner.name,slash+1);
 *slash=0;
 if(!strcmp(owner.name,".")||!strcmp(owner.name,"..")||!realpath(absolute,canonical)||strcmp(canonical,absolute))return 0;

 strcpy(owner.directory,absolute);
 if(lstat(absolute,&owner.parent_identity)||!S_ISDIR(owner.parent_identity.st_mode)||owner.parent_identity.st_uid!=getuid()||(owner.parent_identity.st_mode&0777)!=0700)return 0;

 owner.parent=open(absolute,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
 if(!parent_unchanged())return 0;

 struct stat exists;
 if(!fstatat(owner.parent,owner.name,&exists,AT_SYMLINK_NOFOLLOW)||errno!=ENOENT)return 0;

 if(snprintf(owner.pending,sizeof(owner.pending),"%s.pending",owner.name)<0)return 0;

 owner.fd=openat(owner.parent,owner.pending,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC,0600);
 if(owner.fd<0||fsync(owner.parent))return 0;
 return 1;

}
static int uuid_text(char output[41],const CUuuid*uuid){const unsigned char*b=(const unsigned char*)uuid->bytes;
 return snprintf(output,41,"GPU-%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x",b[0],b[1],b[2],b[3],b[4],b[5],b[6],b[7],b[8],b[9],b[10],b[11],b[12],b[13],b[14],b[15])==40;
 }
CUcontext lifecycle_context(void){return owner.armed&&!owner.closed?owner.context:NULL;}
int lifecycle_error(uint32_t code,int status){request_capture_diagnostic_v1(REQUEST_DIAG_TECHNICAL_FAILURE,code,status,0);capture_error("LIFECYCLE_CONTROL_SOURCE_ERROR");return 0;}
int lifecycle_mark(uint32_t stage){if(!owner.armed||owner.closed)return lifecycle_error(5001,0);if(stage==30)owner.main_returned=1;return capture_mark(stage);}
int lifecycle_value(uint32_t slot,uint32_t expected,uint32_t observed,int synchronization_status){capture_known_sync(slot,synchronization_status);return owner.armed&&!owner.closed&&capture_value(slot,expected,observed);}
int lifecycle_release_primary(void){if(!owner.armed||!owner.retained||owner.released)return lifecycle_error(5002,0);owner.released=driver(cuDevicePrimaryCtxRelease(owner.device),"DRIVER_PRIMARY_RELEASE_ERROR");return owner.released;}
int lifecycle_begin(const char*gpu4_uuid,const char*output){
 const char*mode="main_plus_atexit";
 if(!request_capture_diagnostic_start_v1())return 0;
 if(owner.attempted)return reject(1001);
 owner.attempted=1;

 const char*execute=getenv("TULSHE_SHUTDOWN_CONTROL_EXECUTE"),*visible=getenv("CUDA_VISIBLE_DEVICES"),*physical=getenv("NVIDIA_VISIBLE_DEVICES");

 if(!mode||strcmp(mode,"main_plus_atexit")||!execute||strcmp(execute,"GPU4_ONLY")||!visible||strcmp(visible,"0")||!gpu4_uuid||strlen(gpu4_uuid)!=40||!physical||(strcmp(physical,gpu4_uuid)&&strcmp(physical,"void"))||
  !empty_or_absent("LD_PRELOAD")||!empty_or_absent("LD_AUDIT")||!empty_or_absent("CUDA_INJECTION64_PATH")||!empty_or_absent("TULSHE_CUPTI_PROFILE_CHILD"))return 0;

 umask(0077);
 if(!output_open(output))return 0;

 struct sigaction action={0};
 action.sa_handler=signal_seen;
 sigemptyset(&action.sa_mask);
 if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL))return 0;

 if(!capture_start("main_plus_atexit"))return 0;
 capture_first_cuda();

 int count=0,version=0,major=0,minor=0;
 char name[128]={0},actual[41];
 CUuuid uuid;

 if(!driver(cuInit(0),"DRIVER_INIT_ERROR")||!driver(cuDriverGetVersion(&version),"DRIVER_VERSION_ERROR")||version<12080||!driver(cuDeviceGetCount(&count),"DRIVER_DEVICE_COUNT_ERROR")||count!=1||
  !driver(cuDeviceGet(&owner.device,0),"DRIVER_DEVICE_ERROR")||!driver(cuDeviceGetName(name,sizeof(name),owner.device),"DRIVER_DEVICE_NAME_ERROR")||!strstr(name,"A100")||
  !driver(cuDeviceGetAttribute(&major,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MAJOR,owner.device),"DRIVER_COMPUTE_MAJOR_ERROR")||!driver(cuDeviceGetAttribute(&minor,CU_DEVICE_ATTRIBUTE_COMPUTE_CAPABILITY_MINOR,owner.device),"DRIVER_COMPUTE_MINOR_ERROR")||major!=8||minor!=0||
  !driver(cuDeviceGetUuid_v2(&uuid,owner.device),"DRIVER_UUID_ERROR")||!uuid_text(actual,&uuid)||strcmp(actual,gpu4_uuid))return reject(1002);

 memcpy(owner.expected_gpu_uuid,actual,sizeof(owner.expected_gpu_uuid));
 capture_hardware(actual,version,major,minor);

 if(!driver(cuDevicePrimaryCtxRetain(&owner.context,owner.device),"DRIVER_PRIMARY_RETAIN_ERROR"))return 0;
 owner.retained=1;
 owner.armed=1;
 return lifecycle_mark(10);

}
static int output_publish(void){
 if(owner.fd<0||!parent_unchanged())return 0;
 struct stat initial,after,linked;
 if(fstat(owner.fd,&initial)||!S_ISREG(initial.st_mode)||initial.st_uid!=getuid()||initial.st_nlink!=1||(initial.st_mode&0777)!=0600)return 0;

 FILE*stream=fdopen(owner.fd,"w");
 if(!stream)return 0;
 owner.fd=-1;
 int good=capture_write(stream)&&!interrupted;

 if(fflush(stream)||fsync(fileno(stream)))good=0;
 if(fstat(fileno(stream),&after)||fstatat(owner.parent,owner.pending,&linked,AT_SYMLINK_NOFOLLOW)||after.st_dev!=initial.st_dev||after.st_ino!=initial.st_ino||linked.st_dev!=after.st_dev||linked.st_ino!=after.st_ino||after.st_nlink!=1||(after.st_mode&0777)!=0600)good=0;

 if(fclose(stream))good=0;
 if(!good||interrupted||!parent_unchanged())return 0;

 struct sigaction action={0};
 action.sa_handler=SIG_DFL;
 sigemptyset(&action.sa_mask);
 if(sigaction(SIGTERM,&action,NULL)||sigaction(SIGINT,&action,NULL)||sigaction(SIGALRM,&action,NULL)||interrupted)return 0;

 if(linkat(owner.parent,owner.pending,owner.parent,owner.name,0)||fsync(owner.parent))return 0;
 struct stat published,pending;
 if(fstatat(owner.parent,owner.name,&published,AT_SYMLINK_NOFOLLOW)||fstatat(owner.parent,owner.pending,&pending,AT_SYMLINK_NOFOLLOW)||!S_ISREG(published.st_mode)||published.st_dev!=after.st_dev||published.st_ino!=after.st_ino||pending.st_dev!=after.st_dev||pending.st_ino!=after.st_ino||published.st_nlink!=2||pending.st_nlink!=2||(published.st_mode&0777)!=0600)return 0;
 if(unlinkat(owner.parent,owner.pending,0)||fsync(owner.parent)||!parent_unchanged())return 0;
 if(fstatat(owner.parent,owner.name,&published,AT_SYMLINK_NOFOLLOW)||published.st_dev!=after.st_dev||published.st_ino!=after.st_ino||published.st_nlink!=1)return 0;
 return 1;

}
__attribute__((destructor))static void lifecycle_elf_close(void){
 if(!owner.attempted)return;
 if(!owner.armed||owner.closing||owner.closed){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,74,0,0);_exit(74);}owner.closing=1;
 if(interrupted||!owner.main_returned)capture_error("CONTROL_INTERRUPTED_OR_MAIN_NOT_RETURNED");
 if(!lifecycle_mark(70))capture_error("ELF_FINALIZER_ORDER_UNPROVED");
 CUcontext current=NULL;CUresult shutdown=cuCtxGetCurrent(&current);
 request_capture_diagnostic_v1(REQUEST_DIAG_LIFECYCLE,708,(int32_t)shutdown,0);
 if(!lifecycle_mark(80))capture_error("SHUTDOWN_STAGE_UNPROVED");
 capture_shutdown_closing(owner.main_returned,owner.released,(int)shutdown);
 if(!lifecycle_mark(90))capture_error("MEASUREMENT_READY_UNPROVED");
 int passed=capture_finish();if(interrupted)passed=0;
 owner.closed=1;if(!output_publish()||!passed||interrupted||!diagnostic_ok()){request_capture_diagnostic_v1(REQUEST_DIAG_GUARD_EXIT,75,errno,0);_exit(75);}if(close(owner.parent))_exit(76);owner.parent=-1;
 /* CUPTI remains subscribed through remaining ELF finalizers as a closed
  * launch/resource guard. No CUDA sync/reset is attempted after shutdown. */
}
