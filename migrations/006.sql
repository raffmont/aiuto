-- Administration console: stored settings, email, avatars, course presentation and metrics.

CREATE TABLE site_settings (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    updated_by bigint REFERENCES accounts ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE site_assets (
    name text PRIMARY KEY CHECK (name IN ('logo')),
    media_type text NOT NULL CHECK (media_type IN ('image/png','image/webp','image/jpeg')),
    data bytea NOT NULL CHECK (octet_length(data) BETWEEN 1 AND 1048576),
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE accounts ADD COLUMN email text
    CHECK (email IS NULL OR (char_length(email) BETWEEN 3 AND 254 AND email LIKE '%_@_%'));
CREATE UNIQUE INDEX accounts_email ON accounts (lower(email)) WHERE email IS NOT NULL;

CREATE TABLE account_tokens (
    token_hash text PRIMARY KEY,
    account_id bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('reset','invite')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_at timestamptz
);
CREATE INDEX account_tokens_account ON account_tokens (account_id, created_at);

CREATE TABLE outbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('reset','invite','notification','test')),
    recipient text NOT NULL,
    subject text NOT NULL,
    body text,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','sent','failed')),
    attempts integer NOT NULL DEFAULT 0,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz
);
CREATE INDEX outbox_pending ON outbox (id) WHERE state='queued';

CREATE TABLE avatars (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    style text NOT NULL CHECK (style IN ('stylized','cartoon','photorealistic')),
    origin text NOT NULL CHECK (origin IN ('procedural','generated')),
    prompt text,
    seed bigint,
    config jsonb NOT NULL DEFAULT '{}'::jsonb,
    image bytea CHECK (image IS NULL OR octet_length(image) <= 8388608),
    mouth jsonb,
    state text NOT NULL DEFAULT 'ready' CHECK (state IN ('pending','ready','failed')),
    job_id bigint REFERENCES jobs ON DELETE SET NULL,
    created_by bigint REFERENCES accounts ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (origin='procedural' OR state<>'ready' OR (image IS NOT NULL AND mouth IS NOT NULL))
);

ALTER TABLE courses
    ADD COLUMN avatar_id bigint REFERENCES avatars ON DELETE SET NULL,
    ADD COLUMN voice_en text,
    ADD COLUMN voice_it text;

-- Avatar jobs belong to the administration library rather than to a course.
ALTER TABLE jobs ALTER COLUMN course_id DROP NOT NULL;
ALTER TABLE jobs ADD CONSTRAINT jobs_course_kind CHECK (kind='avatar' OR course_id IS NOT NULL);
-- Existing jobs count as notified; jobs created from now on are announced once by the worker.
ALTER TABLE jobs ADD COLUMN notified boolean NOT NULL DEFAULT true;
ALTER TABLE jobs ALTER COLUMN notified SET DEFAULT false;

CREATE TABLE service_status (
    name text PRIMARY KEY,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE metrics (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    course_id bigint REFERENCES courses ON DELETE SET NULL,
    language text,
    ms integer NOT NULL CHECK (ms >= 0),
    ok boolean NOT NULL DEFAULT true,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX metrics_kind_at ON metrics (kind, at);
CREATE INDEX metrics_at ON metrics (at);

INSERT INTO avatars(name,style,origin,config) VALUES
    ('Teal examiner','stylized','procedural','{"palette":"teal","shape":"round"}'),
    ('Blue examiner','stylized','procedural','{"palette":"blue","shape":"round"}'),
    ('Amber examiner','stylized','procedural','{"palette":"amber","shape":"square"}');

INSERT INTO migrations VALUES (6);
