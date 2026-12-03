# Known limitations

- The spoken examiner uses turn-based HTTP with buffered WAV playback. Pipecat SmallWebRTCTransport and streaming TTS were not implemented. The Three.js avatar falls back to CSS on devices without WebGL 2.
- The candidate browser checks used a synthetic microphone, stub audio and stub answer responses. Physical microphone sessions, actual spoken feedback, audible latency and target-GPU stability still need candidate verification.
- When the Kokoro speech assets are missing or fail to load, spoken prompts return 503. Students can read the question on screen or start typed practice.
- There is one concurrent live exam. A voice turn can wait for an in-flight generation step.
- Generation uses the first 1,600 characters from up to four explicitly mapped teaching sources. Manual review remains required. Duplicate detection uses normalized exact match, plus model prompt guidance.
- The independent true/false model check can only evaluate the supplied source excerpts. A professor must record validation when the key lacks a matching cited verdict. The new verifier has stub-based regression coverage and still needs evaluation with the target model and reviewed bilingual examples.
- Curriculum records can be created, read, and renamed. Deleting curriculum records is outside the prototype.
- Moodle XML conversion preserves supported question text, feedback and fractions as plain text. Rich media and HTML formatting are outside this prototype. Oral questions export as essays.
- The prototype uses direct SQL with psycopg and versioned SQL migrations in place of SQLAlchemy and Alembic.
- The acceptance report records the status of real microphone, external Moodle, independent ratings, and load testing separately.
- The smoke, soak, generation and load checks locate the seeded course through the fixture student's enrollment. The `bank`, `generation` and `load` checks also need the fixture `professor` account on that course's teaching team. They fail with 404 if an administrator has reassigned the seed course.
- The physical-microphone harness measures the browser from answer upload to audible playback. Upload starts 1.45 s after the participant stops speaking, and the harness cannot observe the speaker hardware delay. Operator answers about audibility are subjective.
- Without model files (for example, on a CPU-only verification stack), typed and spoken evaluation and question audio return HTTP 503. Generation jobs stay queued until a worker with a running `llm` service is available.
