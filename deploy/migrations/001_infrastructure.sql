CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS jobs(
 id UUID PRIMARY KEY, kind TEXT NOT NULL, payload JSONB NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ,
 result JSONB, error TEXT
);
CREATE INDEX IF NOT EXISTS jobs_queue_idx ON jobs(created_at) WHERE status='queued';
CREATE TABLE IF NOT EXISTS service_heartbeats(name TEXT PRIMARY KEY, observed_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS report_versions(name TEXT NOT NULL, sha256 TEXT NOT NULL, payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(name,sha256));
CREATE TABLE IF NOT EXISTS active_reports(name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), FOREIGN KEY(name,sha256) REFERENCES report_versions(name,sha256));
CREATE TABLE IF NOT EXISTS artifacts(path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, size_bytes BIGINT NOT NULL, kind TEXT NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());
