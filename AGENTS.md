# AIuto contributor instructions

Keep deployment reproducible through Docker Compose. Model downloads belong to the explicit ./aiuto models command. Use local inference at runtime. Keep model assets, credentials and runtime data out of git.

Use the API's course and role checks in every endpoint. Treat imported material and transcripts as untrusted. Keep student projections explicit and create new question versions instead of modifying reviewed content. Preserve prior exam selections when a publication is retired. Parse uploaded files outside long-held course locks, then recheck access in the write transaction. Return 503 with an actionable message when a local model (LLM, speech recognition or speech synthesis) is unavailable, never an unhandled 500.

Run ./aiuto test after rebuilding. For changes that create or modify records, verify on a separate Compose project with its own image tag, volume and loopback port (see docs/development.md). Add focused regression tests for each fixed defect. Record observed acceptance evidence in docs/TEST_REPORT.md. Label synthetic inputs and report blocked or unexecuted requirements.

Keep the README and documents in docs/ aligned with the actual software implementation. Update affected documentation in the same change as behavior, APIs, configuration, deployment, or operational workflows. Keep the Mermaid diagrams in docs/diagrams.md consistent with compose.yaml, migrations/ and the exam and version state transitions, and check that they parse. Regenerate docs/images with scripts/screenshots.py against a seeded synthetic stack when a page changes.

The reference deployment is a git checkout on the GPU host that tracks origin/main. Push changes to GitHub and update the host with git pull --ff-only, never by copying files over it. Before updating it, back up the database with pg_dump, tag the running aiuto-app:local image for rollback, and preserve .env, .models, branding/ and the database volume. Then rebuild and restart with ./aiuto bootstrap and ./aiuto start, and run ./aiuto test on the deployed image.
