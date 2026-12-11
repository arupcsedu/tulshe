-- Readiness intents remain separate from inference and every credit ledger.
-- Extend only the installed two-A100 image/music/video preparation allowlist.
ALTER TABLE model_preparations
 DROP CONSTRAINT model_preparations_capability_id_check,
 DROP CONSTRAINT model_preparations_physical_device_check,
 ADD CONSTRAINT model_preparations_capability_id_check CHECK(capability_id IN (
  'text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16',
  'image-flux-klein','song-acestep15','video-kandinsky6-lite','video-kandinsky-native720')),
 ADD CONSTRAINT model_preparations_physical_device_check CHECK(physical_device IN (0,4)),
 ADD CONSTRAINT model_preparations_capability_device_check CHECK(
  (capability_id IN ('text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16','image-flux-klein') AND physical_device=0)
  OR (capability_id IN ('song-acestep15','video-kandinsky6-lite','video-kandinsky-native720') AND physical_device=4));
ALTER TABLE model_preparation_device
 DROP CONSTRAINT model_preparation_device_physical_device_check,
 ADD CONSTRAINT model_preparation_device_physical_device_check CHECK(physical_device IN (0,4));
INSERT INTO model_preparation_device(physical_device) VALUES(4);
