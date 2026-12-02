ALTER TABLE accounts ALTER COLUMN password_hash DROP NOT NULL;
ALTER TABLE accounts ADD COLUMN disabled boolean NOT NULL DEFAULT false;

CREATE TABLE sso_identities (
    provider text NOT NULL CHECK (provider IN ('microsoft','google')),
    tenant text NOT NULL,
    subject text NOT NULL,
    actor bigint NOT NULL REFERENCES accounts ON DELETE CASCADE,
    PRIMARY KEY (provider,tenant,subject),
    UNIQUE (provider,tenant,actor)
);

CREATE TABLE sso_flows (
    state_hash text PRIMARY KEY,
    browser_hash text NOT NULL,
    provider text NOT NULL,
    nonce text NOT NULL,
    verifier text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '10 minutes'
);
CREATE INDEX sso_flows_expiry ON sso_flows (expires_at);

ALTER TABLE exams ADD COLUMN input_mode text NOT NULL DEFAULT 'voice'
    CHECK (input_mode IN ('voice','text'));
ALTER TABLE exam_questions DROP CONSTRAINT exam_questions_exam_id_fkey,
    ADD FOREIGN KEY (exam_id) REFERENCES exams ON DELETE CASCADE;
ALTER TABLE turns DROP CONSTRAINT turns_exam_id_fkey,
    ADD FOREIGN KEY (exam_id) REFERENCES exams ON DELETE CASCADE;
CREATE INDEX exams_student ON exams (student_id,id);
CREATE INDEX exams_created ON exams (created_at);
CREATE INDEX audit_at ON audit (at);

CREATE TABLE fixture_seeds (
    course_id bigint PRIMARY KEY REFERENCES courses ON DELETE CASCADE
);
INSERT INTO fixture_seeds
SELECT DISTINCT c.id FROM courses c JOIN audit a ON a.course_id=c.id
WHERE c.synthetic AND a.action='course.seeded';

INSERT INTO migrations VALUES (3);
