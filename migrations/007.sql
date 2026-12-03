-- Avatars from uploaded pictures and course voices created from speech samples.

ALTER TABLE avatars DROP CONSTRAINT avatars_origin_check;
ALTER TABLE avatars ADD CONSTRAINT avatars_origin_check CHECK (origin IN ('procedural','generated','uploaded'));
-- The uploaded picture is kept only until the avatar is ready, so a failed job can be retried.
ALTER TABLE avatars ADD COLUMN source bytea CHECK (source IS NULL OR octet_length(source) <= 10485760);
-- Who confirmed that the person shown or heard agreed to this use, and when.
ALTER TABLE avatars ADD COLUMN consent jsonb;
ALTER TABLE avatars ADD CONSTRAINT avatars_upload_consent CHECK (origin <> 'uploaded' OR consent IS NOT NULL);

-- A custom voice is a speaker embedding taken from speech samples. The samples themselves are not stored.
-- Kokoro speaks with the base voice of each language, and the tone colour converter applies the embedding.
CREATE TABLE voices (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    embedding real[] NOT NULL CHECK (cardinality(embedding) = 256),
    base_en text NOT NULL,
    base_it text NOT NULL,
    tau real NOT NULL DEFAULT 0.3 CHECK (tau BETWEEN 0.1 AND 1.0),  -- converter sampling temperature
    speech_seconds real NOT NULL CHECK (speech_seconds > 0),
    consent jsonb NOT NULL,
    created_by bigint REFERENCES accounts ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Speaker embeddings of the Kokoro base voices, computed once from a synthetic sample sentence.
CREATE TABLE voice_bases (
    voice text PRIMARY KEY,
    embedding real[] NOT NULL CHECK (cardinality(embedding) = 256),
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO migrations VALUES (7);
