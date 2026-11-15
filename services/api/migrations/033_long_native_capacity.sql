-- Explicit local engineering capacity for the measured one-A100 performer
-- preset. This is queued work planning, not a billing meter or an SLO claim.
-- Preserve stricter running-job exclusion and any higher operator ceiling.
UPDATE resource_pools
SET max_admitted_gpu_millis=GREATEST(max_admitted_gpu_millis,6000000),
    policy_version='local-capacity-v2-long-native'
WHERE id='gpu-image';
