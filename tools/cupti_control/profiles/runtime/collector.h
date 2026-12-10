#ifndef TULSHE_PRIVATE_CUPTI_COLLECTOR_H
#define TULSHE_PRIVATE_CUPTI_COLLECTOR_H
#include <stdint.h>
#include <stdio.h>
#include <cuda.h>
#include <cupti.h>

/* Control captures only. No production measurement authority is conferred. */
int capture_start(const char *mode, unsigned expected, int deny_buffers);
void capture_first_cuda(void);
void capture_final_sync(int confirmed);
void capture_error(const char *code);
void capture_cuda_error(const char *operation, int status);
void capture_hardware(const char *uuid, int driver_version, int major, int minor);
void capture_counter(unsigned value);
void capture_runtime_version(int version);
void capture_context_released(int released);
void capture_graph(CUgraph graph, CUgraphExec executable, unsigned expected_nodes);
int capture_finish(void);
int capture_conflict_probe(void);
int capture_write(FILE *output);
void capture_cleanup(void);
#ifdef CAPTURE_CPU_TEST
int capture_cpu_test(const char *name, FILE *output);
void capture_runtime_version(int version);
#endif
#endif
