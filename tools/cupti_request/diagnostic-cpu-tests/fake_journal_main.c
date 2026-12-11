#define _GNU_SOURCE
#include "../request_capture.h"
#include "../diagnostic.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static const char*fault;
int __real_poll(struct pollfd*,nfds_t,int);
ssize_t __real_write(int,const void*,size_t);
int __wrap_poll(struct pollfd*f,nfds_t n,int timeout){
 if(fault&&!strcmp(fault,"poll_timeout"))return 0;
 return __real_poll(f,n,timeout);
}
ssize_t __wrap_write(int fd,const void*data,size_t size){
 if(fault&&!strcmp(fault,"write_error")){errno=EIO;return-1;}
 if(fault&&!strcmp(fault,"write_eagain")){errno=EAGAIN;return-1;}
 if(fault&&!strcmp(fault,"write_short"))return __real_write(fd,data,size/2);
 return __real_write(fd,data,size);
}
static void*worker(void*value){
 uintptr_t id=(uintptr_t)value;DiagnosticContext own={1,(uint32_t)(307+id),100+id};diagnostic_context_set(own);
 for(unsigned i=0;i<16;i++)request_capture_diagnostic_v1(4,0,0,id*16+i);
 DiagnosticContext observed=diagnostic_context_get();
 return(void*)(uintptr_t)(observed.domain!=own.domain||observed.cbid!=own.cbid||observed.sequence!=own.sequence);
}
int main(int argc,char**argv){
 if(argc!=2)return 64;
 const char*mode=argv[1];
 if(!strcmp(mode,"before_start")){request_capture_diagnostic_v1(4,0,0,10);return request_capture_diagnostic_start_v1()?90:81;}
 if(!strcmp(mode,"readonly_stdout")&&dup2(STDIN_FILENO,STDOUT_FILENO)<0)return 65;
 if(!request_capture_diagnostic_start_v1())return 81;
 if(!request_capture_diagnostic_start_v1())return 66;
 if(!(fcntl(STDOUT_FILENO,F_GETFL)&O_NONBLOCK))return 70;
 if(!strcmp(mode,"positive")){
  int quiet=open("/dev/null",O_WRONLY|O_CLOEXEC);if(quiet<0||dup2(quiet,STDOUT_FILENO)<0)return 67;close(quiet);
  diagnostic_context_set((DiagnosticContext){1,307,123});
  diagnostic_collector_error("UNSUPPORTED_RUNTIME_LAUNCH_OR_GRAPH_MODE",1);
  request_capture_diagnostic_v1(1,4201,0,0);
  diagnostic_api_error("DRIVER_CLOSE_PUSH_ERROR",201);
 }else if(!strcmp(mode,"threads")){
  pthread_t threads[8];for(uintptr_t i=0;i<8;i++)if(pthread_create(&threads[i],NULL,worker,(void*)i))return 68;
  for(unsigned i=0;i<8;i++){void*result=NULL;if(pthread_join(threads[i],&result)||result)return 69;}
 }else if(!strcmp(mode,"quota")){
  for(unsigned i=0;i<2050;i++)request_capture_diagnostic_v1(4,0,0,i);
 }else if(!strcmp(mode,"byte_quota")){
  diagnostic_context_set((DiagnosticContext){UINT32_MAX,UINT32_MAX,UINT64_MAX});
  static const char code[]="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";
  for(unsigned i=0;i<2050;i++)diagnostic_api_error(code,INT_MIN);
 }else if(!strcmp(mode,"bad_code"))diagnostic_collector_error("private prompt\n",1);
 else if(!strcmp(mode,"unknown_event"))request_capture_diagnostic_v1(99,0,0,0);
 else if(!strcmp(mode,"false_first"))diagnostic_collector_error("FIRST_ERROR",0);
 else if(!strcmp(mode,"repeated_first")){diagnostic_collector_error("FIRST_ERROR",1);diagnostic_collector_error("SECOND_ERROR",1);}
 else if(!strcmp(mode,"second_error")){diagnostic_collector_error("FIRST_ERROR",1);diagnostic_collector_error("SECOND_ERROR",0);}
 else if(!strcmp(mode,"poll_timeout")||!strcmp(mode,"write_error")||!strcmp(mode,"write_eagain")||!strcmp(mode,"write_short")){
  fault=mode;request_capture_diagnostic_v1(4,0,0,10);
 }else request_capture_diagnostic_v1(4,0,0,10);
 return diagnostic_ok()?0:81;
}
