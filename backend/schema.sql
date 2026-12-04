-- Enable pgvector (safe to run again if it's already on)
CREATE EXTENSION IF NOT EXISTS vector;

-- Drop children first, then parents, so the file can be re-run during development
DROP TABLE IF EXISTS results      CASCADE;
DROP TABLE IF EXISTS runs         CASCADE;
DROP TABLE IF EXISTS test_cases   CASCADE;
DROP TABLE IF EXISTS requirements CASCADE;
DROP TABLE IF EXISTS code_chunks  CASCADE;
DROP TABLE IF EXISTS projects     CASCADE;


-- A codebase + spec that SmartQA is testing
CREATE TABLE projects (
    id          INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT NOT NULL,
    source      TEXT,                               -- GitHub URL or zip filename
    spec        TEXT,                               -- the requirements document
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- The project's code, split into function-sized pieces and embedded for RAG
CREATE TABLE code_chunks (
    id          INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    file_path   TEXT NOT NULL,
    start_line  INT,
    end_line    INT,
    content     TEXT NOT NULL,
    embedding   vector(384)
);

-- Fast nearest-neighbour search on the embeddings (cosine distance)
CREATE INDEX code_chunks_embedding_idx ON code_chunks USING hnsw (embedding vector_cosine_ops);


-- Testable requirements extracted from the spec by the Requirement Analyst
CREATE TABLE requirements (
    id            INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id    INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    req_code      TEXT NOT NULL,                    -- e.g. 'REQ-1'
    description   TEXT NOT NULL,
    is_ambiguous  BOOLEAN NOT NULL DEFAULT false,
    notes         TEXT                              -- why it was flagged
);


-- Tests written by the Test Designer, one requirement -> many tests
CREATE TABLE test_cases (
    id              INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    requirement_id  INT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,                  -- pytest function name
    description     TEXT,
    code            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected'))
);


-- One execution of the pipeline for a project
CREATE TABLE runs (
    id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id   INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'running'
                 CHECK (status IN ('running', 'paused', 'done', 'failed')),
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ                        -- NULL until the run ends
);


-- The outcome of one test in one run, plus the Triage agent's verdict
CREATE TABLE results (
    id             INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id         INT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    test_case_id   INT NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
    outcome        TEXT NOT NULL
                   CHECK (outcome IN ('passed', 'failed', 'error', 'skipped')),
    error_message  TEXT,
    verdict        TEXT                             -- only set for failures
                   CHECK (verdict IN ('real_bug', 'broken_test', 'env_issue')),
    explanation    TEXT,
    bug_report     TEXT                             -- drafted only for real bugs
);
