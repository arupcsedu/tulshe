#ifndef TULSHE_MAYA_REQUEST_INPUT_CUSTODY_H
#define TULSHE_MAYA_REQUEST_INPUT_CUSTODY_H
#include <stdint.h>
/* No CUDA, Python, normalization or marker mutation. Every success returns1.
 * Call before first CUDA; caller retains returned FDs through its DT_FINI. */
int request_input_seal_v1(const char*path,const char*sha256,int*readonly_sealed_fd,uint64_t*size);
int request_file_pin_v1(const char*path,const char*sha256,uint64_t maximum,int private_required);
int request_gpu0_lock_v1(const char*poison_sha256,int*lock_fd);
#ifdef REQUEST_INPUT_CPU_TEST
/* These selectors/hooks do not exist in the production object. */
int request_input_test_paths_v1(const char*lock_path,const char*poison_path);
void request_input_test_hash_hook_v1(void(*hook)(void));
#endif
#endif
