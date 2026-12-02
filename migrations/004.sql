ALTER TABLE courses ADD COLUMN archived_at timestamptz;

CREATE TABLE course_professors (
    course_id bigint NOT NULL REFERENCES courses,
    professor_id bigint NOT NULL REFERENCES accounts,
    PRIMARY KEY (course_id, professor_id)
);
CREATE INDEX course_professors_by_professor ON course_professors (professor_id, course_id);
CREATE INDEX courses_by_owner ON courses (owner) WHERE archived_at IS NULL;

INSERT INTO migrations VALUES (4);
