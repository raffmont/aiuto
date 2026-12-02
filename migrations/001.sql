CREATE TABLE IF NOT EXISTS migrations (version integer PRIMARY KEY);
CREATE TABLE IF NOT EXISTS accounts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text UNIQUE NOT NULL, password_hash text NOT NULL,
    role text NOT NULL CHECK (role IN ('administrator','professor','student','auditor'))
);
CREATE TABLE IF NOT EXISTS login_sessions (
    token_hash text PRIMARY KEY, csrf text NOT NULL, actor bigint NOT NULL REFERENCES accounts,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '12 hours'
);
CREATE TABLE IF NOT EXISTS courses (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, title text NOT NULL,
    owner bigint NOT NULL REFERENCES accounts, synthetic boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS enrollments (
    course_id bigint REFERENCES courses, student_id bigint REFERENCES accounts,
    PRIMARY KEY(course_id, student_id)
);
CREATE TABLE IF NOT EXISTS years (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    label text NOT NULL, UNIQUE(course_id, label), UNIQUE(course_id,id)
);
CREATE TABLE IF NOT EXISTS topics (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    year_id bigint NOT NULL, label text NOT NULL, UNIQUE(course_id,id),
    FOREIGN KEY(course_id,year_id) REFERENCES years(course_id,id)
);
CREATE TABLE IF NOT EXISTS objectives (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    topic_id bigint NOT NULL, description text NOT NULL, UNIQUE(course_id,id),
    FOREIGN KEY(course_id,topic_id) REFERENCES topics(course_id,id)
);
CREATE TABLE IF NOT EXISTS sources (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    title text NOT NULL, provenance text NOT NULL, kind text NOT NULL,
    sha256 text NOT NULL, body text NOT NULL, scope_only boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(course_id,id)
);
CREATE TABLE IF NOT EXISTS objective_sources (
    course_id bigint NOT NULL, objective_id bigint NOT NULL, source_id bigint NOT NULL,
    PRIMARY KEY(objective_id,source_id), FOREIGN KEY(course_id,objective_id) REFERENCES objectives(course_id,id),
    FOREIGN KEY(course_id,source_id) REFERENCES sources(course_id,id)
);
CREATE TABLE IF NOT EXISTS questions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    UNIQUE(course_id,id)
);
CREATE TABLE IF NOT EXISTS versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL,
    question_id bigint NOT NULL, parent_id bigint REFERENCES versions,
    objective_id bigint, item jsonb NOT NULL, flags jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','rejected')),
    created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(course_id,id),
    FOREIGN KEY(course_id,question_id) REFERENCES questions(course_id,id),
    FOREIGN KEY(course_id,objective_id) REFERENCES objectives(course_id,id)
);
CREATE TABLE IF NOT EXISTS publications (
    version_id bigint PRIMARY KEY, course_id bigint NOT NULL, published_at timestamptz NOT NULL DEFAULT now(),
    retired_at timestamptz, FOREIGN KEY(course_id,version_id) REFERENCES versions(course_id,id)
);
CREATE TABLE IF NOT EXISTS imports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    name text NOT NULL, kind text NOT NULL, details jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS exams (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, course_id bigint NOT NULL REFERENCES courses,
    student_id bigint NOT NULL REFERENCES accounts, mode text NOT NULL CHECK (mode IN ('training','simulation')),
    language text NOT NULL CHECK (language IN ('en','it')), state text NOT NULL DEFAULT 'ready',
    position integer NOT NULL DEFAULT 0, revision integer NOT NULL DEFAULT 0,
    followup text, consent boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS exams_one_live ON exams ((true)) WHERE state NOT IN ('finished','stopped','error');
CREATE TABLE IF NOT EXISTS exam_questions (
    exam_id bigint REFERENCES exams, position integer, version_id bigint NOT NULL REFERENCES publications,
    PRIMARY KEY(exam_id,position)
);
CREATE TABLE IF NOT EXISTS turns (
    exam_id bigint REFERENCES exams, position integer, attempt integer NOT NULL DEFAULT 0, scores jsonb NOT NULL,
    feedback text NOT NULL, transcript text, transcript_expires timestamptz,
    PRIMARY KEY(exam_id,position,attempt)
);
CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, course_id bigint NOT NULL REFERENCES courses,
    actor bigint NOT NULL REFERENCES accounts, priority integer NOT NULL DEFAULT 0,
    state text NOT NULL DEFAULT 'queued', payload jsonb NOT NULL, result jsonb NOT NULL DEFAULT '[]'::jsonb,
    error text, updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_pending ON jobs (priority DESC,id) WHERE state='queued';
CREATE TABLE IF NOT EXISTS audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor bigint NOT NULL REFERENCES accounts,
    course_id bigint REFERENCES courses, action text NOT NULL, details jsonb NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO migrations VALUES (1) ON CONFLICT DO NOTHING;
