ALTER TABLE credit_lots ADD COLUMN frozen boolean NOT NULL DEFAULT false;
ALTER TABLE purchases ADD COLUMN receipt_hash text;
ALTER TABLE purchases ADD COLUMN period_end timestamptz;
ALTER TABLE purchases ADD COLUMN effective_plan text;
CREATE TABLE fiat_events (id text PRIMARY KEY, transaction_id text NOT NULL REFERENCES purchases(transaction_id), kind text NOT NULL, currency text NOT NULL, amount_minor integer NOT NULL, channel text NOT NULL, version integer NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(transaction_id,version));
CREATE TRIGGER immutable_fiat BEFORE UPDATE OR DELETE ON fiat_events FOR EACH ROW EXECUTE FUNCTION immutable_record();
