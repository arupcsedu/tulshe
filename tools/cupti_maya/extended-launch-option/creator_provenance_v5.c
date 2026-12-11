/* Additive zero-attribute Driver652 kernel creator option. The parent header
 * ABI is unchanged. The collector validates configuration and exact frames;
 * external native type calibration remains a separate prerequisite. */
#include "creator_provenance.h"
#include "numeric_map.h"
#include <limits.h>

typedef struct {uint32_t thread_id,frame,active;uint64_t last_sequence;} CreatorThread;
struct CreatorProvenance{
 CreatorLimits limits;CreatorFrame*frames;uint32_t*bindings;CreatorThread*threads;
 NumericMap by_thread,by_node,by_node_id,by_correlation;
 uint32_t frame_count,binding_count,thread_count,active_count;int finished;const char*error;
};
static int reject(CreatorProvenance*c,const char*code){if(c&&!c->error)c->error=code;return CREATOR_FAILED;}
static int ready(CreatorProvenance*c){return c&&!c->error&&!c->finished;}
static int known(uint32_t cbid){return cbid==307||cbid==281||cbid==652||cbid==216;}
static int maps_ok(const CreatorProvenance*c){return !c->by_thread.failed&&!c->by_node.failed&&!c->by_node_id.failed&&!c->by_correlation.failed;}
static const NumericEntry*lookup(const NumericMap*m,uint64_t a,uint64_t b){
 if(!m||m->failed||!m->rows)return NULL;
 uint32_t start=(uint32_t)numeric_mix(a^numeric_mix(b+UINT64_C(0x9e3779b97f4a7c15)))&(m->capacity-1u);
 for(uint32_t step=0;step<128&&step<m->capacity;step++){
  const NumericEntry*e=&m->rows[(start+step)&(m->capacity-1u)];if(!e->used)return NULL;if(e->a==a&&e->b==b)return e;
 }
 return NULL;
}
static CreatorThread*thread_find(CreatorProvenance*c,uint32_t thread){
 NumericEntry*e=numeric_slot(&c->by_thread,thread,0,0);return e&&e->value<c->thread_count?&c->threads[e->value]:NULL;
}
CreatorProvenance*creator_create(CreatorLimits limits){
 if(!limits.maximum_frames||limits.maximum_frames>65536||!limits.maximum_threads||limits.maximum_threads>256)return NULL;
 CreatorProvenance*c=calloc(1,sizeof(*c));if(!c)return NULL;c->limits=limits;
 c->frames=calloc(limits.maximum_frames,sizeof(*c->frames));c->bindings=calloc(limits.maximum_frames,sizeof(*c->bindings));c->threads=calloc(limits.maximum_threads,sizeof(*c->threads));
 if(!c->frames||!c->bindings||!c->threads||!numeric_init(&c->by_thread,limits.maximum_threads)||!numeric_init(&c->by_node,limits.maximum_frames)||!numeric_init(&c->by_node_id,limits.maximum_frames)||!numeric_init(&c->by_correlation,limits.maximum_frames)){creator_destroy(c);return NULL;}
 return c;
}
void creator_destroy(CreatorProvenance*c){if(!c)return;numeric_clear(&c->by_thread);numeric_clear(&c->by_node);numeric_clear(&c->by_node_id);numeric_clear(&c->by_correlation);free(c->frames);free(c->bindings);free(c->threads);free(c);}
int creator_enter(CreatorProvenance*c,uint32_t thread,uint32_t context,uint32_t stream,uint32_t correlation,uint32_t cbid,uint64_t sequence,int captured){
 if(!ready(c))return reject(c,"CREATOR_ENTER_AFTER_ERROR_OR_FINISH");
 if(!thread)return reject(c,"CREATOR_THREAD_REQUIRED");
 CreatorThread*t=thread_find(c,thread);if(!maps_ok(c))return reject(c,"CREATOR_INDEX_FAILURE");
 if(t&&t->active)return reject(c,"NESTED_CREATOR_API");
 if(!known(cbid))return CREATOR_UNASSIGNED;
 if(captured!=0&&captured!=1)return reject(c,"CREATOR_CAPTURE_BOOLEAN_REQUIRED");
 if(!captured)return CREATOR_UNASSIGNED;
 if(!context||!correlation||!sequence)return reject(c,"CREATOR_IDENTITY_REQUIRED");
 if(c->frame_count==c->limits.maximum_frames)return reject(c,"CREATOR_FRAME_QUOTA");
 if(!t){
  if(c->thread_count==c->limits.maximum_threads)return reject(c,"CREATOR_THREAD_QUOTA");
  NumericEntry*e=numeric_slot(&c->by_thread,thread,0,1);if(!e)return reject(c,"CREATOR_INDEX_FAILURE");
  e->value=c->thread_count;t=&c->threads[c->thread_count++];t->thread_id=thread;
 }
 if(sequence<=t->last_sequence)return reject(c,"CREATOR_THREAD_SEQUENCE_REUSED");
 if(numeric_slot(&c->by_correlation,context,correlation,0))return reject(c,"CREATOR_CORRELATION_REUSED");
 NumericEntry*e=numeric_slot(&c->by_correlation,context,correlation,1);if(!e)return reject(c,"CREATOR_INDEX_FAILURE");
 uint32_t index=c->frame_count++;e->value=index;t->frame=index;t->active=1;t->last_sequence=sequence;c->active_count++;
 c->frames[index]=(CreatorFrame){.thread_id=thread,.context_id=context,.stream_id=stream,.correlation_id=correlation,.cbid=cbid,.capture_active=1,.enter_sequence=sequence,.derived_type=cbid==281?1u:cbid==216?2u:0u,.status=INT32_MIN};
 return CREATOR_OK;
}
int creator_created(CreatorProvenance*c,uint32_t thread,uint32_t context,uint32_t graph,uint64_t node,uint64_t sequence,uint32_t raw_type){
 if(!ready(c))return reject(c,"CREATOR_NODE_AFTER_ERROR_OR_FINISH");
 if(!thread)return reject(c,"CREATOR_THREAD_REQUIRED");
 CreatorThread*t=thread_find(c,thread);if(!maps_ok(c))return reject(c,"CREATOR_INDEX_FAILURE");
 if(!t||!t->active)return CREATOR_UNASSIGNED;
 CreatorFrame*f=&c->frames[t->frame];
 if(!context||context!=f->context_id||!graph||!node||sequence<=t->last_sequence)return reject(c,"CREATOR_NODE_IDENTITY_OR_PHASE_MISMATCH");
 if(f->node_id)return reject(c,"AMBIGUOUS_MULTIPLE_CREATED_NODES");
 if(numeric_slot(&c->by_node,graph,node,0)||numeric_slot(&c->by_node_id,node,0,0))return reject(c,"CREATOR_NODE_IDENTITY_REUSED");
 NumericEntry*e=numeric_slot(&c->by_node,graph,node,1),*id=numeric_slot(&c->by_node_id,node,0,1);if(!e||!id)return reject(c,"CREATOR_INDEX_FAILURE");
 e->value=id->value=t->frame;c->bindings[c->binding_count++]=t->frame;
 f->graph_id=graph;f->node_id=node;f->created_sequence=sequence;f->raw_callback_type=raw_type;t->last_sequence=sequence;
 return CREATOR_OK;
}
int creator_exit(CreatorProvenance*c,uint32_t thread,uint32_t context,uint32_t stream,uint32_t correlation,uint32_t cbid,uint64_t sequence,int captured,int32_t status){
 if(!ready(c))return reject(c,"CREATOR_EXIT_AFTER_ERROR_OR_FINISH");
 if(!thread)return reject(c,"CREATOR_THREAD_REQUIRED");
 CreatorThread*t=thread_find(c,thread);if(!maps_ok(c))return reject(c,"CREATOR_INDEX_FAILURE");
 if(!t||!t->active){if(known(cbid)&&captured)return reject(c,"CREATOR_EXIT_WITHOUT_ENTER");return CREATOR_UNASSIGNED;}
 CreatorFrame*f=&c->frames[t->frame];
 if(captured!=1||context!=f->context_id||stream!=f->stream_id||correlation!=f->correlation_id||cbid!=f->cbid||sequence<=t->last_sequence)return reject(c,"CREATOR_EXIT_IDENTITY_OR_PHASE_MISMATCH");
 f->exit_sequence=sequence;f->status=status;f->closed=1;t->active=0;t->last_sequence=sequence;c->active_count--;
 if(status)return reject(c,"CREATOR_API_FAILED");
 if(!f->node_id)return reject(c,"CREATOR_NODE_MISSING");
 return CREATOR_OK;
}
const CreatorFrame*creator_find(const CreatorProvenance*c,uint32_t graph,uint64_t node){
 if(!c)return NULL;
 const NumericEntry*e=lookup(&c->by_node,graph,node);return e&&e->value<c->frame_count?&c->frames[e->value]:NULL;
}
int creator_validate_query(CreatorProvenance*c,uint32_t graph,uint64_t node,uint64_t sequence,int32_t status,uint32_t type){
 if(!ready(c))return reject(c,"CREATOR_QUERY_AFTER_ERROR_OR_FINISH");
 const CreatorFrame*found=creator_find(c,graph,node);if(!found)return CREATOR_UNASSIGNED;
 CreatorFrame*f=&c->frames[(uint32_t)(found-c->frames)];
 if(!f->closed||f->status||sequence<=f->exit_sequence||sequence<=f->last_query_sequence)return reject(c,"CREATOR_QUERY_PHASE_MISMATCH");
 if(status||type!=f->derived_type)return reject(c,"CREATOR_DRIVER_QUERY_DISAGREEMENT");
 if(f->query_checks==UINT32_MAX)return reject(c,"CREATOR_QUERY_COUNT_OVERFLOW");
 f->query_checks++;f->last_query_sequence=sequence;return CREATOR_OK;
}
int creator_finish(CreatorProvenance*c,int require_queries){
 if(!ready(c))return reject(c,"CREATOR_DUPLICATE_OR_FAILED_FINISH");
 if(require_queries!=0&&require_queries!=1)return reject(c,"CREATOR_REQUIRE_QUERY_BOOLEAN");
 if(c->active_count)return reject(c,"UNCLOSED_CREATOR_API");
 for(uint32_t i=0;i<c->frame_count;i++){
  const CreatorFrame*f=&c->frames[i];if(!f->closed||f->status||!f->node_id||!f->created_sequence||!f->exit_sequence)return reject(c,"INCOMPLETE_CREATOR_BINDING");
  if(require_queries&&!f->query_checks)return reject(c,"CREATOR_QUERY_CROSSCHECK_MISSING");
 }
 c->finished=1;return CREATOR_OK;
}
int creator_type(const CreatorProvenance*c,uint32_t graph,uint64_t node,uint32_t*type){
 if(!c||c->error||!type)return CREATOR_FAILED;
 const CreatorFrame*f=creator_find(c,graph,node);if(!f)return CREATOR_UNASSIGNED;
 if(!f->closed||f->status||!f->node_id)return CREATOR_FAILED;
 *type=f->derived_type;return CREATOR_OK;
}
uint32_t creator_frame_count(const CreatorProvenance*c){return c?c->frame_count:0;}
const CreatorFrame*creator_frame_at(const CreatorProvenance*c,uint32_t ordinal){return c&&ordinal<c->frame_count?&c->frames[ordinal]:NULL;}
uint32_t creator_binding_count(const CreatorProvenance*c){return c?c->binding_count:0;}
const CreatorFrame*creator_binding_at(const CreatorProvenance*c,uint32_t ordinal){return c&&ordinal<c->binding_count?&c->frames[c->bindings[ordinal]]:NULL;}
const char*creator_error(const CreatorProvenance*c){return c?c->error:"CREATOR_ALLOCATION_FAILED";}
uint64_t creator_probes(const CreatorProvenance*c){return c?c->by_thread.probes+c->by_node.probes+c->by_node_id.probes+c->by_correlation.probes:0;}
size_t creator_memory(const CreatorProvenance*c){return c?sizeof(*c)+(size_t)c->limits.maximum_frames*(sizeof(CreatorFrame)+sizeof(uint32_t))+(size_t)c->limits.maximum_threads*sizeof(CreatorThread)+(size_t)(c->by_thread.capacity+c->by_node.capacity+c->by_node_id.capacity+c->by_correlation.capacity)*sizeof(NumericEntry):0;}
