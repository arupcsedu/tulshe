#ifndef TULSHE_PRIVATE_LATE_WITNESS_H
#define TULSHE_PRIVATE_LATE_WITNESS_H
#include "../request_capture.h"
#include <cuda.h>
/* Production entrypoint. Called once after early BEGIN, before Python.
 * This DSO must have an explicit DT_NEEDED edge to the early collector DSO.
 * Register its ordinary atexit callback only after Py_RunMain has completed.
 * Its ELF finalizer performs a CPU-only custody audit and no CUDA calls. */
int request_late_witness_arm_v1(const RequestWitnessAPI *api);
int request_late_witness_register_v1(void);
#ifdef REQUEST_WITNESS_CPU_TEST
typedef struct {
 CUresult (*init)(unsigned); CUresult (*version)(int*); CUresult (*count)(int*);
 CUresult (*device)(CUdevice*,int); CUresult (*name)(char*,int,CUdevice);
 CUresult (*uuid)(CUuuid*,CUdevice); CUresult (*attribute)(int*,CUdevice_attribute,CUdevice);
 CUresult (*retain)(CUcontext*,CUdevice); CUresult (*release)(CUdevice);
 CUresult (*push)(CUcontext); CUresult (*pop)(CUcontext*);
 CUresult (*allocate)(CUdeviceptr*,size_t); CUresult (*free)(CUdeviceptr);
 CUresult (*htod)(CUdeviceptr,const void*,size_t); CUresult (*dtoh)(void*,CUdeviceptr,size_t);
 CUresult (*module)(CUmodule*,const void*); CUresult (*function)(CUfunction*,CUmodule,const char*);
 CUresult (*unload)(CUmodule); CUresult (*stream)(CUstream*,unsigned);
 CUresult (*stream_destroy)(CUstream); CUresult (*sync)(CUstream);
 CUresult (*launch)(CUfunction,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,CUstream,void**,void**);
} LateWitnessDriver;
void request_late_witness_set_cpu_driver(const LateWitnessDriver *driver);
void request_late_witness_set_cpu_registration_failure(int value);
#endif
#endif
