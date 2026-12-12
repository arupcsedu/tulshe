-- Add only the exact licensed LTX2.5 audio-driven native profile on GPU4.
-- Preparation neither generates media nor reserves or spends credits.
ALTER TABLE model_preparations
 DROP CONSTRAINT model_preparations_capability_id_check,
 DROP CONSTRAINT model_preparations_capability_device_check,
 ADD CONSTRAINT model_preparations_capability_id_check CHECK(capability_id IN (
  'text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16',
  'image-flux-klein','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720',
  'video-wan22-performer','video-ltx25-audio')),
 ADD CONSTRAINT model_preparations_capability_device_check CHECK(
  (capability_id IN ('text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein') AND physical_device=0)
  OR (capability_id IN ('song-acestep15','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio') AND physical_device=4));
