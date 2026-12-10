-- Extend the closed readiness allowlist without changing original receipts,
-- model qualification, physical placement, activation identity or finances.
ALTER TABLE model_preparations
  DROP CONSTRAINT model_preparations_capability_id_check,
  ADD CONSTRAINT model_preparations_capability_id_check
    CHECK(capability_id IN ('text-qwen35-9b','image-flux-klein-pair-edit','text-qwen38-27b-64k-bf16'));
