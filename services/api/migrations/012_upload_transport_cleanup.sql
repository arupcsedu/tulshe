ALTER TABLE upload_sessions ADD COLUMN last_link_expires_at timestamptz;
ALTER TABLE upload_sessions ADD COLUMN transport_cleaned boolean NOT NULL DEFAULT false;
