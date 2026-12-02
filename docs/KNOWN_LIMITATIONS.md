# Known limitations

- The spoken examiner uses turn-based HTTP with buffered WAV playback. Pipecat SmallWebRTCTransport and streaming TTS were not implemented. The Three.js avatar falls back to CSS on devices without WebGL 2.
- There is one concurrent live exam. A voice turn can wait for an in-flight generation step.
- Generation uses the first 1,600 characters from up to four explicitly mapped teaching sources. Manual review remains required. Duplicate detection uses normalized exact match, plus model prompt guidance.
- Curriculum records can be created, read, and renamed. Deleting curriculum records is outside the prototype.
- Moodle XML conversion preserves supported question text, feedback and fractions as plain text. Rich media and HTML formatting are outside this prototype. Oral questions export as essays.
- The prototype uses direct SQL with psycopg and versioned SQL migrations in place of SQLAlchemy and Alembic.
- The acceptance report records the status of real microphone, external Moodle, independent ratings, and load testing separately.
