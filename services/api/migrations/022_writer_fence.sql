CREATE TABLE operations_writer_fence(id integer PRIMARY KEY CHECK(id=1),active_cell text NOT NULL,epoch bigint NOT NULL CHECK(epoch>0),lease_until timestamptz NOT NULL,updated_by text REFERENCES users(id),updated_at timestamptz NOT NULL DEFAULT now());
INSERT INTO operations_writer_fence(id,active_cell,epoch,lease_until) VALUES(1,'local-development',1,now()+interval '5 minutes');
