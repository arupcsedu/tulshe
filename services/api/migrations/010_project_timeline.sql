ALTER TABLE projects ADD COLUMN timeline jsonb NOT NULL DEFAULT '{"clips":[],"captions":[],"master_asset_id":null,"master_offset_ms":0,"width":1280,"height":720}';
