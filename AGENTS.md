# AIuto contributor instructions

Keep deployment reproducible through Docker Compose. Model downloads belong to the explicit ./aiuto models command. Use local inference at runtime. Keep model assets, credentials and runtime data out of git.

Use the API's course and role checks in every endpoint. Treat imported material and transcripts as untrusted. Keep student projections explicit and create new question versions instead of modifying reviewed content. Preserve prior exam selections when a publication is retired. Parse uploads before opening the course write transaction, and map unavailable local models to 503 responses rather than unhandled errors.

Run ./aiuto test after rebuilding. Record observed acceptance evidence in docs/TEST_REPORT.md. Label synthetic inputs and report blocked or unexecuted requirements. Run checks that create or modify records in a separate Compose project (`-p aiuto-<name>`) with its own env file, database volume and loopback port, then remove it with `down -v`. Never point checks at the live project's database volume.

Keep the README and documents in docs/ aligned with the actual software implementation. Update affected documentation in the same change as behavior, APIs, configuration, deployment, or operational workflows. Keep the screenshots in docs/images/ current with the visible workflow, captured from the synthetic seed. Keep the Mermaid figures in docs/architecture.md aligned with compose.yaml, the SQL migrations, the session states in backend/exams.py and the job states in backend/worker.py.

The canonical repository is github.com/raffmont/aiuto (default branch `main`). The reference GPU deployment lives at /home/rmontella/devel/aiuto on the target host and runs as Compose project `aiuto`. Before upgrading it, write a private pg_dump into .runtime/ with umask 077 and tag the running aiuto-app:local image for rollback. Sync code without .env, .models, .docker-data, .runtime or .git, then run ./aiuto bootstrap, ./aiuto start, ./aiuto status and ./aiuto test.
