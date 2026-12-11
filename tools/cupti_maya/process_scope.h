#ifndef TULSHE_MAYA_PROCESS_SCOPE_H
#define TULSHE_MAYA_PROCESS_SCOPE_H
/* Applies an additional mandatory filter; preserves the container's existing
 * filter. No Python, CUDA, model, network or service lifecycle exists here. */
int request_process_scope_apply_v1(void);
int request_process_scope_single_tgid_v1(void);
#endif
