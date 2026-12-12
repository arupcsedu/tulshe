-- Add only the exact prompt-first LTX2.5/WAN2.2 story profiles on GPU4.
-- Preparation neither generates media nor reserves or spends credits.
ALTER TABLE model_preparations
 DROP CONSTRAINT model_preparations_capability_id_check,
 DROP CONSTRAINT model_preparations_capability_device_check,
 ADD CONSTRAINT model_preparations_capability_id_check CHECK(capability_id IN (
  'text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16',
  'image-flux-klein','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720',
  'video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22')),
 ADD CONSTRAINT model_preparations_capability_device_check CHECK(
  (capability_id IN ('text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein') AND physical_device=0)
  OR (capability_id IN ('song-acestep15','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio','video-ltx25','video-wan22') AND physical_device=4));

-- One physical media execution remains fenced. Reserve at most two full story
-- planning ceilings in its queue; these estimates are never billed usage.
UPDATE resource_pools
SET max_admitted_gpu_millis=GREATEST(max_admitted_gpu_millis,21600000),
    policy_version='local-capacity-v3-story-video'
WHERE id='gpu-media';
