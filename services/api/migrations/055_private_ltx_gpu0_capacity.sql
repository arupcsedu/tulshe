-- Reserve the full accepted LTX video deadline on the private GPU0 lane.
-- Running-device exclusion remains one; this is queue accounting, not usage.
UPDATE resource_pools SET max_admitted_gpu_millis=GREATEST(max_admitted_gpu_millis,10800000),
 policy_version='local-capacity-v3-private-ltx-zero' WHERE id='gpu-image';
