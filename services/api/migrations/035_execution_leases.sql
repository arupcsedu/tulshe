-- Control-plane allocation receipts, not CUDA/kernel measurements or wallet units.
CREATE TABLE execution_leases (
 id text PRIMARY KEY,
 job_id text NOT NULL REFERENCES jobs(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 claim_ordinal integer NOT NULL CHECK(claim_ordinal>0),
 lease_token_sha256 text NOT NULL UNIQUE CHECK(lease_token_sha256 ~ '^[a-f0-9]{64}$'),
 route text NOT NULL, capability_id text NOT NULL,
 model_id text, release_id text,
 pins_sha256 text NOT NULL CHECK(pins_sha256 ~ '^[a-f0-9]{64}$'),
 task_queue text NOT NULL, pool_id text NOT NULL,
 gpu_policy_profile text NOT NULL,
 physical_device smallint CHECK(physical_device IN (0,4)),
 placement_status text NOT NULL CHECK(placement_status IN ('cpu','known','unknown')),
 claimed_at timestamptz NOT NULL,
 last_confirmed_at timestamptz NOT NULL,
 last_expires_at timestamptz NOT NULL,
 closed_at timestamptz, effective_end_at timestamptz,
 close_reason text CHECK(close_reason IN ('completed','partial','failed','cancelled','safety_hold','provider_deferred','expired','superseded')),
 clock_anomaly boolean NOT NULL DEFAULT false,
 rate_status text NOT NULL CHECK(rate_status IN ('configured','missing','invalid','not_applicable','unknown_placement')),
 rate_profile_id text, rate_profile_version text, rate_profile_sha256 text,
 rate_currency text, hourly_usd text,
 UNIQUE(job_id,claim_ordinal),
 CHECK((placement_status='known')=(physical_device IS NOT NULL)),
 CHECK(last_confirmed_at>=claimed_at AND last_expires_at>last_confirmed_at),
 CHECK((closed_at IS NULL AND effective_end_at IS NULL AND close_reason IS NULL)
    OR (closed_at IS NOT NULL AND effective_end_at IS NOT NULL AND close_reason IS NOT NULL
        AND effective_end_at>=claimed_at AND effective_end_at<=last_expires_at)),
 CHECK((rate_status='configured' AND rate_profile_id IS NOT NULL AND rate_profile_version IS NOT NULL
        AND rate_profile_sha256 IS NOT NULL AND rate_currency IS NOT NULL AND hourly_usd IS NOT NULL
        AND rate_profile_sha256 ~ '^[a-f0-9]{64}$' AND rate_currency='USD'
        AND hourly_usd ~ '^(0|[1-9][0-9]{0,5})(\.[0-9]{1,8})?$')
    OR (rate_status<>'configured' AND rate_profile_id IS NULL AND rate_profile_version IS NULL
        AND rate_profile_sha256 IS NULL AND rate_currency IS NULL AND hourly_usd IS NULL))
);
CREATE INDEX execution_leases_page ON execution_leases(claimed_at DESC,id ASC);
CREATE INDEX execution_leases_scope ON execution_leases(workspace_id,pool_id,claimed_at DESC,id ASC);
CREATE INDEX execution_leases_open ON execution_leases(job_id) WHERE closed_at IS NULL;
CREATE INDEX admin_execution_reports_retained ON admin_actions(created_at)
 WHERE kind='operations.execution_report'
 AND (state IN ('queued','running') OR (state='completed' AND result ? 'items'));

CREATE FUNCTION guard_execution_lease_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN
   RAISE EXCEPTION 'Execution lease receipts cannot be deleted';
 END IF;
 IF OLD.closed_at IS NOT NULL AND NEW IS DISTINCT FROM OLD THEN
   RAISE EXCEPTION 'Closed execution lease receipts are immutable';
 END IF;
 IF (to_jsonb(NEW)-ARRAY['last_confirmed_at','last_expires_at','closed_at','effective_end_at','close_reason','clock_anomaly'])
    IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['last_confirmed_at','last_expires_at','closed_at','effective_end_at','close_reason','clock_anomaly']) THEN
   RAISE EXCEPTION 'Execution lease identity and allocation snapshot are immutable';
 END IF;
 IF NEW.last_confirmed_at<OLD.last_confirmed_at OR NEW.last_expires_at<OLD.last_expires_at
    OR (OLD.clock_anomaly AND NOT NEW.clock_anomaly) THEN
   RAISE EXCEPTION 'Execution lease confirmation cannot move backwards';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER execution_lease_receipt_guard BEFORE UPDATE OR DELETE ON execution_leases
 FOR EACH ROW EXECUTE FUNCTION guard_execution_lease_receipt();
