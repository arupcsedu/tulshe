#ifndef TULSHE_PRIVATE_MIXED_GRAPH_CONTROL_H
#define TULSHE_PRIVATE_MIXED_GRAPH_CONTROL_H
#include <stdint.h>
#include <stdio.h>
#include <cuda.h>
#include <cupti.h>
#include "request_capture.h"
/* Main owns ordinary cuCtxCreate and every CUDA object; host retains GPU0EX. */
int capture_start(const char*mode);
void capture_first_cuda(void);
void capture_hardware(const char*uuid,int driver,int major,int minor);
int capture_driver_result(const char*operation,int status);
void capture_error(const char*code);
void capture_cuda_error(const char*operation,int status);
void capture_final_sync(int confirmed);
/* Main supplies the exact owned handles from its enumerated, topology- and
 * type-validated three-node source graph. Opaque resource handles are not
 * CUDA query inputs. Historical clone IDs do not require live host handles. */
int capture_control_graph(CUgraph graph,CUgraphExec executable,CUgraphNode kernel_a,CUgraphNode copy,CUgraphNode kernel_b);
int capture_counters(uint32_t a,uint32_t b);
int capture_query_live_nodes(void);
int capture_finish(void);
int capture_write(FILE*output);
#endif
