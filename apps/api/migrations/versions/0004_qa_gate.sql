CREATE TABLE qa_gate_runs (
 id uuid PRIMARY KEY,
 created_at timestamptz NOT NULL,
 org_id uuid NOT NULL REFERENCES organizations(id),
 target text NOT NULL,
 plan varchar(64) NOT NULL DEFAULT 'brain',
 passed boolean NOT NULL,
 total integer NOT NULL,
 attempts_json jsonb NOT NULL DEFAULT '[]',
 final_failures_json jsonb NOT NULL DEFAULT '[]',
 started_at text NOT NULL,
 finished_at text NOT NULL
);
CREATE INDEX ix_qa_gate_runs_org_id ON qa_gate_runs(org_id);
CREATE INDEX ix_qa_gate_runs_target ON qa_gate_runs(org_id, target);

CREATE TABLE org_qa_gate_config (
    org_id UUID PRIMARY KEY REFERENCES organizations(id),
    target_url TEXT NOT NULL,
    plan VARCHAR(64) NOT NULL DEFAULT 'generic',
    max_attempts INTEGER NOT NULL DEFAULT 3,
    enabled BOOLEAN NOT NULL DEFAULT FALSE
);
