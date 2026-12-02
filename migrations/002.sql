CREATE OR REPLACE FUNCTION enforce_version_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id<>OLD.id OR NEW.course_id<>OLD.course_id OR NEW.question_id<>OLD.question_id
        OR NEW.parent_id IS DISTINCT FROM OLD.parent_id OR NEW.objective_id IS DISTINCT FROM OLD.objective_id
        OR NEW.item IS DISTINCT FROM OLD.item OR NEW.flags IS DISTINCT FROM OLD.flags
        OR NEW.created_at<>OLD.created_at OR OLD.status<>'draft' OR NEW.status='draft' THEN
        RAISE EXCEPTION 'Question version is immutable';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION enforce_publication() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='UPDATE' AND (OLD.version_id<>NEW.version_id OR OLD.course_id<>NEW.course_id
        OR OLD.published_at<>NEW.published_at OR OLD.retired_at IS NOT NULL OR NEW.retired_at IS NULL) THEN
        RAISE EXCEPTION 'Publication is immutable apart from retirement';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM versions WHERE id=NEW.version_id AND course_id=NEW.course_id AND status='approved') THEN
        RAISE EXCEPTION 'Publication requires an approved version';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS immutable_version ON versions;
CREATE TRIGGER immutable_version BEFORE UPDATE ON versions FOR EACH ROW EXECUTE FUNCTION enforce_version_update();
DROP TRIGGER IF EXISTS approved_publication ON publications;
CREATE TRIGGER approved_publication BEFORE INSERT OR UPDATE ON publications FOR EACH ROW EXECUTE FUNCTION enforce_publication();
INSERT INTO migrations VALUES (2) ON CONFLICT DO NOTHING;
