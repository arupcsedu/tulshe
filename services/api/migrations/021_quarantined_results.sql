CREATE TABLE quarantined_results(job_id text PRIMARY KEY REFERENCES jobs(id),asset_id text REFERENCES assets(id),result_ciphertext jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT now());
