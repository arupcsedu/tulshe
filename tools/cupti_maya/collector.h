#ifndef TULSHE_PRIVATE_INDEXED_COLLECTOR_H
#define TULSHE_PRIVATE_INDEXED_COLLECTOR_H
#include <stdint.h>
#include <stdio.h>
#include <cuda.h>
#include <cupti.h>
#include "request_capture.h"
int capture_start(const char *mode);
void capture_process_scope(void);
void capture_input_pins(const char*input,const char*assets,const char*poison,uint64_t size);
int capture_driver_result(const char *operation,int status);
void capture_first_cuda(void);
void capture_final_sync(int confirmed);
void capture_error(const char *code);
void capture_hardware(const char *uuid,int driver,int major,int minor);
int capture_mark(uint32_t stage);
int capture_value(uint32_t slot,uint64_t expected,uint64_t observed);
int capture_finish(void);
int capture_write(FILE *output);
int capture_is_valid(void);
void capture_closing(int python_status,int main_returned,int retained,int synchronized,int reset,int released,int inactive);
void capture_runtime_version(int version);
int capture_reference(uint32_t owner_id,uint32_t retained,int status);
int capture_atexit_registration(void);
void capture_shutdown_closing(int python_status,int main_returned,int driver_status);
#endif
