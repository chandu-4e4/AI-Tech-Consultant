CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY,client_name TEXT NOT NULL,project_title TEXT NOT NULL,hourly_rate_usd REAL,
 status TEXT NOT NULL,current_version INTEGER DEFAULT 0,owner TEXT,started INTEGER,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS transcripts(
 id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),meeting_number INTEGER,meeting_title TEXT,
 meeting_date TEXT,is_followup INTEGER,raw_text TEXT,metadata TEXT,fingerprint TEXT,token_estimate INTEGER,
 processed INTEGER DEFAULT 0,created_at TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(project_id,fingerprint));
CREATE TABLE IF NOT EXISTS segments(transcript_id TEXT REFERENCES transcripts(id),offset INTEGER,payload TEXT,PRIMARY KEY(transcript_id,offset));
CREATE TABLE IF NOT EXISTS sow_versions(
 id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),transcript_id TEXT REFERENCES transcripts(id),
 version_number INTEGER,status TEXT,sow_document_json TEXT,approved_by TEXT,approved_at TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(project_id,version_number));
CREATE TABLE IF NOT EXISTS decisions(id TEXT PRIMARY KEY,version_id TEXT REFERENCES sow_versions(id),
 action TEXT,reviewer TEXT,comments TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS sow_learnings(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),
 source_event_id TEXT REFERENCES decisions(id),feedback_note TEXT,rule_category TEXT,is_active INTEGER DEFAULT 1,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS llm_telemetry(run_id TEXT,project_id TEXT REFERENCES projects(id),agent TEXT,
 payload TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(run_id,agent));
