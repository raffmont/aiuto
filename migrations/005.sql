ALTER TABLE accounts ADD COLUMN display_name text
    CHECK (display_name IS NULL OR char_length(display_name) BETWEEN 1 AND 160);

INSERT INTO migrations VALUES (5);
