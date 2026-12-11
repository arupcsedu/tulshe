#define _GNU_SOURCE
#include "request_capture.h"
#include "diagnostic.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/* This sink never calls CUDA/CUPTI, takes the collector lock, allocates a
 * trace, or writes application data. Its distinct mutex orders each complete
 * numeric record. A sink/quota failure is sticky; the owner must require
 * diagnostic_ok() before accepting a positive native outcome. */
#define JOURNAL_MAX_BYTES (1024u * 1024u)
#define JOURNAL_MAX_RECORDS 2048u
static pthread_mutex_t journal_mutex=PTHREAD_MUTEX_INITIALIZER;
static atomic_int bad;
static int journal_fd=-1;
static unsigned journal_records,collector_errors;
static size_t journal_bytes;
static uint64_t previous_time;
static _Thread_local DiagnosticContext context;

DiagnosticContext diagnostic_context_get(void){return context;}
void diagnostic_context_set(DiagnosticContext value){context=value;}
int diagnostic_ok(void){return journal_fd>=0&&!atomic_load(&bad);}
static void failed(void){atomic_store(&bad,1);}
static int same_fd(const struct stat*a,const struct stat*b){
 return a->st_dev==b->st_dev&&a->st_ino==b->st_ino&&a->st_mode==b->st_mode&&a->st_uid==b->st_uid&&a->st_gid==b->st_gid;
}
static int code_part(char output[100],const char*code){
 if(!code){memcpy(output,"null",5);return 1;}
 size_t n=strnlen(code,97);if(!n||n>96)return 0;
 for(size_t i=0;i<n;i++)if(!((code[i]>='A'&&code[i]<='Z')||(code[i]>='0'&&code[i]<='9')||code[i]=='_'))return 0;
 output[0]='"';memcpy(output+1,code,n);output[n+1]='"';output[n+2]=0;return 1;
}
static void emit_locked(const char*event,const char*code,uint32_t technical,int32_t status,uint64_t detail,int first){
 if(atomic_load(&bad))return;
 if(journal_fd<0||journal_records>=JOURNAL_MAX_RECORDS){failed();return;}
 char code_json[100],line[1024];struct timespec stamp;
 if(!code_part(code_json,code)||clock_gettime(CLOCK_MONOTONIC,&stamp)||stamp.tv_sec<0||stamp.tv_nsec<0||stamp.tv_nsec>=1000000000L){failed();return;}
 uint64_t seconds=(uint64_t)stamp.tv_sec,nanoseconds=(uint64_t)stamp.tv_nsec;
 if(seconds>(UINT64_MAX-nanoseconds)/1000000000u){failed();return;}
 uint64_t now=seconds*1000000000u+nanoseconds;
 long tid=syscall(SYS_gettid);pid_t pid=getpid();
 if(!now||now<previous_time||tid<=0||(uint64_t)tid>UINT32_MAX||pid<=0||(uint64_t)pid>UINT32_MAX){failed();return;}
 int length=snprintf(line,sizeof(line),"{\"schema_version\":\"tulshe-cupti-failure-journal-v1\",\"event\":\"%s\",\"ordinal\":%u,\"monotonic_ns\":%"PRIu64",\"code\":%s,\"technical_code\":%"PRIu32",\"status\":%"PRId32",\"detail\":%"PRIu64",\"callback_domain\":%"PRIu32",\"callback_id\":%"PRIu32",\"callback_sequence\":%"PRIu64",\"host_thread_id\":%ld,\"process_id\":%ld,\"first_collector_error\":%s,\"qualification_relaxed\":false}\n",event,journal_records,now,code_json,technical,status,detail,context.domain,context.cbid,context.sequence,tid,(long)pid,first?"true":"false");
 if(length<=0||(size_t)length>=sizeof(line)||(size_t)length>JOURNAL_MAX_BYTES-journal_bytes){failed();return;}
 /* Every row is below PIPE_BUF. poll bounds lack of consumer progress; no
  * retry can duplicate a partial record. EINTR or short writes fail closed. */
 struct pollfd writable={journal_fd,POLLOUT,0};
 if(poll(&writable,1,100)!=1||(writable.revents&(POLLERR|POLLHUP|POLLNVAL))||!(writable.revents&POLLOUT)){failed();return;}
 ssize_t written=write(journal_fd,line,(size_t)length);
 if(written!=length){failed();return;}
 journal_records++;journal_bytes+=(size_t)length;previous_time=now;
}
int request_capture_diagnostic_start_v1(void){
 pthread_mutex_lock(&journal_mutex);
 if(journal_fd>=0){int good=!atomic_load(&bad);pthread_mutex_unlock(&journal_mutex);return good;}
 if(atomic_load(&bad)){pthread_mutex_unlock(&journal_mutex);return 0;}
 struct stat before,after,linked;int flags=fcntl(STDOUT_FILENO,F_GETFL);
 if(flags<0||(flags&O_ACCMODE)==O_RDONLY||fstat(STDOUT_FILENO,&before)||(!S_ISFIFO(before.st_mode)&&!S_ISSOCK(before.st_mode))){failed();pthread_mutex_unlock(&journal_mutex);return 0;}
 int retained=fcntl(STDOUT_FILENO,F_DUPFD_CLOEXEC,3);
 if(retained<0||fstat(retained,&after)||fstat(STDOUT_FILENO,&linked)||!same_fd(&before,&after)||!same_fd(&after,&linked)){
  if(retained>=0)close(retained);
  failed();pthread_mutex_unlock(&journal_mutex);return 0;
 }
 /* dup shares its open-file description with original stdout. Nonblocking
  * therefore also applies to stdout until native entry redirects it before
  * Python. This makes the single write finite even if another writer consumes
  * pipe/socket capacity after poll; EAGAIN/short writes are sticky failures. */
 int observed_flags;
 if(fcntl(retained,F_SETFL,flags|O_NONBLOCK)<0||(observed_flags=fcntl(retained,F_GETFL))<0||!(observed_flags&O_NONBLOCK)){close(retained);failed();pthread_mutex_unlock(&journal_mutex);return 0;}
 journal_fd=retained;emit_locked("journal_started",NULL,0,0,0,0);
 int good=!atomic_load(&bad);pthread_mutex_unlock(&journal_mutex);return good;
}
void request_capture_diagnostic_v1(uint32_t event,uint32_t technical,int32_t status,uint64_t detail){
 static const char*const names[]={NULL,"technical_failure","cuda_failure","runtime_version","lifecycle","guard_exit"};
 pthread_mutex_lock(&journal_mutex);
 if(event<1||event>5)failed();else emit_locked(names[event],NULL,technical,status,detail,0);
 pthread_mutex_unlock(&journal_mutex);
}
void diagnostic_collector_error(const char*code,int first){
 pthread_mutex_lock(&journal_mutex);
 if(!code||(first!=0&&first!=1)||first!=(collector_errors==0))failed();
 else{emit_locked("collector_error",code,0,0,0,first);collector_errors++;}
 pthread_mutex_unlock(&journal_mutex);
}
void diagnostic_api_error(const char*code,int status){
 if(!status)return;
 pthread_mutex_lock(&journal_mutex);emit_locked("cuda_failure",code,0,(int32_t)status,0,0);pthread_mutex_unlock(&journal_mutex);
}
