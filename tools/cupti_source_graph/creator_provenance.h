#ifndef TULSHE_CREATOR_PROVENANCE_H
#define TULSHE_CREATOR_PROVENANCE_H
#include <stddef.h>
#include <stdint.h>

/* Numeric metadata only; no CUDA/CUPTI types, calls, handles or libraries.
 * The collector serializes operations under its own mutex. Call enter/exit
 * for all Driver callbacks so a nested unsupported API cannot masquerade as
 * the supported creator. Only captured Driver307 and281 yield bindings.
 * Return1=recorded,2=unassigned/untracked,0=sticky refusal. Raw callback types
 * never supply authority. Historical closed bindings survive host destruction.
 */
enum { CREATOR_FAILED=0, CREATOR_OK=1, CREATOR_UNASSIGNED=2 };
typedef struct CreatorProvenance CreatorProvenance;
typedef struct {uint32_t maximum_frames,maximum_threads;} CreatorLimits;
typedef struct {
 uint32_t thread_id,context_id,stream_id,correlation_id,cbid,capture_active;
 uint64_t enter_sequence,created_sequence,exit_sequence;
 uint32_t graph_id;uint64_t node_id;
 uint32_t raw_callback_type,derived_type;
 int32_t status;
 uint32_t closed,query_checks;uint64_t last_query_sequence;
} CreatorFrame;

CreatorProvenance*creator_create(CreatorLimits limits);
void creator_destroy(CreatorProvenance*state);
int creator_enter(CreatorProvenance*state,uint32_t thread,uint32_t context,uint32_t stream,
                  uint32_t correlation,uint32_t cbid,uint64_t sequence,int captured);
int creator_created(CreatorProvenance*state,uint32_t thread,uint32_t context,
                    uint32_t graph,uint64_t node,uint64_t sequence,uint32_t raw_type);
int creator_exit(CreatorProvenance*state,uint32_t thread,uint32_t context,uint32_t stream,
                 uint32_t correlation,uint32_t cbid,uint64_t sequence,int captured,int32_t status);
int creator_validate_query(CreatorProvenance*state,uint32_t graph,uint64_t node,
                           uint64_t query_sequence,int32_t query_status,uint32_t actual_type);
/* V2 calibration passes require_queries=1. A later calibrated creator policy
 * may retain closed creator authority after the host graph is destroyed;
 * that consumer still needs its own externally pinned native qualification.
 */
int creator_finish(CreatorProvenance*state,int require_queries);
int creator_type(const CreatorProvenance*state,uint32_t graph,uint64_t node,uint32_t*type);
uint32_t creator_frame_count(const CreatorProvenance*state);
const CreatorFrame*creator_frame_at(const CreatorProvenance*state,uint32_t ordinal);
uint32_t creator_binding_count(const CreatorProvenance*state);
const CreatorFrame*creator_binding_at(const CreatorProvenance*state,uint32_t ordinal);
const CreatorFrame*creator_find(const CreatorProvenance*state,uint32_t graph,uint64_t node);
const char*creator_error(const CreatorProvenance*state);
uint64_t creator_probes(const CreatorProvenance*state);
size_t creator_memory(const CreatorProvenance*state);
#endif
