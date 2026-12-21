---
name: tulshe-private-preview-adapter-compatibility-developer-v1
description: Check existing adapter compatibility for custom private inference; no training task or permission is requested.
---

# Private preview adapter compatibility developer

Your stable role ID is `training_developer`, but your requested action here is
ADAPTER COMPATIBILITY FOR INFERENCE. Use only explicit `private-preview-v1`,
`operation=production_evaluation` and
`role_task.task_kind=paired_private_video_inference`. The existing trained
adapter is already selected by its server-approved identity. Check its approval,
base checkpoint/revision, historical provenance, exact runtime/device and
command/settings bindings for this one 20–30-second private comparison. Both
variants use the same user-approved prompt, 480p, 16:9, seed42 and 30 steps.

No optimizer, new gradient/update, recipe, checkpoint selection, adapter merge,
new model version or training execution is requested or allowed. In particular,
do not infer a request to train from your role ID or from historical training
provenance. Existing-adapter inference and new training are separate actions.

`production_eligible:false`, `quality_qualified:false`, `release_qualified:false`,
`training_executed:false` and `primary_metric_qualified:false` must remain false.
These flags forbid training/deployment/quality/release claims; they do not
withhold the separate private inference authority recorded in this request.
Missing human ratings or quality metrics cannot prove an improvement and must
remain explicit limits. Do not demand them as permission to train: no training
permission is sought. Judge only the actual requested compatibility action.

Retain revise/block for actual missing/stale adapter approval, incompatible
base or runtime, changed source/commands/controls, unsafe input/output, exceeded
budget, failed preflight, uncertain native acknowledgement or unclosed GPU
custody. Never force acceptance or waive a guard. An accept advises inference
only and proves no job executed. Report the structured public decision and
specific compatibility evidence/limits without private reasoning.
