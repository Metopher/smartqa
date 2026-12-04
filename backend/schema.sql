-- Enable pgvector (safe to run again if it's already on)
CREATE EXTENSION IF NOT EXISTS vector;

-- Drop children first, then parents, so the file can be re-run during development
DROP TABLE IF EXISTS chat_messages CASCADE;
DROP TABLE IF EXISTS mutants       CASCADE;
DROP TABLE IF EXISTS mutation_runs CASCADE;
DROP TABLE IF EXISTS fixes         CASCADE;
DROP TABLE IF EXISTS llm_calls     CASCADE;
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
    notes         TEXT,                             -- why it was flagged
    source_text   TEXT,                             -- the spec sentence it came from
    change_status TEXT NOT NULL DEFAULT 'new'       -- set by the spec diff
                  CHECK (change_status IN ('new', 'changed', 'unchanged'))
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


-- ===== AI Lab =====

-- Every LLM call: which agent, how many tokens, how long, did it work
CREATE TABLE llm_calls (
    id             INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id     INT REFERENCES projects(id) ON DELETE CASCADE,
    agent          TEXT NOT NULL,                   -- analyst, designer, triage, fixer...
    model          TEXT NOT NULL,
    input_tokens   INT NOT NULL DEFAULT 0,
    output_tokens  INT NOT NULL DEFAULT 0,
    latency_ms     INT NOT NULL DEFAULT 0,
    ok             BOOLEAN NOT NULL DEFAULT true,   -- false if the answer was unusable
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A patch proposed by the Fixer agent for a real bug, and whether it was verified
CREATE TABLE fixes (
    id             INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    result_id      INT NOT NULL REFERENCES results(id) ON DELETE CASCADE,
    explanation    TEXT,
    diff           TEXT NOT NULL,                   -- unified diff of the change
    target_passed  BOOLEAN NOT NULL,                -- does the failing test pass now?
    tests_passed   INT NOT NULL,
    tests_failed   INT NOT NULL,
    regressions    TEXT,                            -- tests that passed before and fail now
    verified       BOOLEAN NOT NULL,                -- target passes and no regressions
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Mutation testing: one session per project run of the mutation tester
CREATE TABLE mutation_runs (
    id           INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id   INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'running'
                 CHECK (status IN ('running', 'done', 'failed')),
    total        INT NOT NULL DEFAULT 0,
    killed       INT NOT NULL DEFAULT 0,
    message      TEXT,                              -- progress or error text
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);

-- One small planted change ("mutant") and whether any test caught it
CREATE TABLE mutants (
    id               INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mutation_run_id  INT NOT NULL REFERENCES mutation_runs(id) ON DELETE CASCADE,
    file_path        TEXT NOT NULL,
    line             INT NOT NULL,
    description      TEXT NOT NULL,                 -- e.g. "> changed to >="
    source_line      TEXT,                          -- the original line of code
    killed           BOOLEAN NOT NULL,
    killed_by        TEXT                           -- names of the tests that caught it
);

-- Ask SmartQA: the chat history of a project
CREATE TABLE chat_messages (
    id          INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  INT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content     TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
