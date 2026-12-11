#ifndef TULSHE_DRIVER_SHUTDOWN_CONTROL_H
#define TULSHE_DRIVER_SHUTDOWN_CONTROL_H
#include <stdint.h>
#include <cuda.h>
/* Root controls actual GPU4 execution. Main/atexit known GPU work only. */
int lifecycle_begin(const char*expected_gpu4_uuid,const char*output);
CUcontext lifecycle_context(void);
int lifecycle_mark(uint32_t stage);
int lifecycle_value(uint32_t slot,uint32_t expected,uint32_t observed,int synchronization_status);
int lifecycle_release_primary(void);
int lifecycle_error(uint32_t code,int status);
#endif
