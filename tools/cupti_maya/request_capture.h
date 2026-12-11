#ifndef TULSHE_PRIVATE_REQUEST_CAPTURE_ABI_H
#define TULSHE_PRIVATE_REQUEST_CAPTURE_ABI_H
#include <stdint.h>
#define REQUEST_CAPTURE_ABI_VERSION 1u
enum RequestDiagnosticEvent {REQUEST_DIAG_TECHNICAL_FAILURE=1,REQUEST_DIAG_CUDA_FAILURE=2,REQUEST_DIAG_RUNTIME_VERSION=3,REQUEST_DIAG_LIFECYCLE=4,REQUEST_DIAG_GUARD_EXIT=5};
int request_capture_diagnostic_start_v1(void);
void request_capture_diagnostic_v1(uint32_t event,uint32_t technical_code,int32_t status,uint64_t detail);
enum RequestStage {
 REQUEST_BEFORE_PYTHON=10, REQUEST_AFTER_PYTHON=20,
 REQUEST_BEFORE_MAIN_RETURN=30, REQUEST_LATE_ATEXIT_ENTER=40,
 REQUEST_LATE_GPU_READBACK=50, REQUEST_LATE_NATIVE_CLEANUP=60,
 REQUEST_EARLY_DSO_CLOSE=70, REQUEST_DRIVER_SHUTDOWN_OBSERVED=80,
 REQUEST_MEASUREMENT_READY=90
};
enum RequestValueSlot {REQUEST_EAGER_VALUE=1,REQUEST_WARMUP_VALUE=2,
 REQUEST_RESET_VALUE=3,REQUEST_GRAPH_VALUE=4,REQUEST_LATE_VALUE=5};
typedef struct {
 uint32_t abi_version,struct_size;
 int (*mark)(uint32_t stage);
 int (*value)(uint32_t slot,uint64_t expected,uint64_t observed);
 int (*fail)(uint32_t technical_code);
} RequestWitnessAPI;
/* All return1 on success,0 on rejection. Root owns actual admission/execution.
 * BEGIN is called from a native entrypoint before Python or late DSO loading.
 * The separate early-loaded DSO closes capture at its DT_FINI after application
 * finalizers; no request measurement is qualified at python_end alone. */
int request_capture_begin_v1(const char*mode,const char*gpu0_uuid,const char*output);
int request_capture_python_end_v1(int status);
int request_capture_main_return_v1(void);
int request_capture_mark_v1(uint32_t stage);
int request_capture_value_v1(uint32_t slot,uint64_t expected,uint64_t observed);
int request_capture_fail_v1(uint32_t technical_code);
const RequestWitnessAPI*request_capture_witness_api_v1(void);
/* Available only after exact CLI GPU UUID was verified by the Driver API. */
const char*request_capture_expected_gpu_uuid_v1(void);
/* The fixed late witness reports only its own successful primary-context
 * retain/release. It never resets or releases Runtime-owned references. */
int request_capture_witness_reference_v1(uint32_t retained,int status);
int request_capture_release_owner_reference_v1(void);
/* Called exactly once after ordinary atexit registration, after Py_RunMain. */
int request_capture_atexit_registered_v1(void);
#endif
