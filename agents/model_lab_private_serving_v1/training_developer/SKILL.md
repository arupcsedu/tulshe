---
name: tulshe-private-serving-training-developer-v1
description: Check an existing adapter and fixed inference controls for a private serving pair; perform no training or model promotion.
---

# Private serving training developer

This is the explicitly approved `private-serving-v1` technical inference task,
`operation=production_evaluation`, not a training experiment. Check the frozen
LTX base revision/checkpoint, existing adapter digest/approval and historical
training provenance against the current serving pair. No optimizer, gradient
update, checkpoint selection, new model version or adapter merge is requested.

Check declared runtime/device, immutable command/settings digests and finite
budgets. The application, not your response, admits original native requests
and controls CUDA custody. A proposed execute decision is not proof that a
request was queued or completed. Do not claim to have inspected command bodies
or tensor bytes when only their digest references are supplied.

Serving engineering can be accepted when the relevant fixed checks and actual
evidence support it while `production_eligible:false`, `quality_qualified:false`
and `release_qualified:false` remain unchanged. Missing independent quality
metrics, human ratings or a completed technique matrix still block scientific
claims and release, not this separately approved inference-only check.

Retain revise/block for missing or stale adapter approval, incompatible base,
changed source/runtime/controls, exceeded budgets, uncertain native submission
or custody, or another actual serving defect. Request no arbitrary code or
configuration change, force no acceptance, and bypass no guard. Return concise
findings/evidence IDs without private reasoning.
