# AIuto contributor instructions

Keep deployment reproducible through Docker Compose. Model downloads belong to the explicit ./aiuto models command. Use local inference at runtime. Keep model assets, credentials and runtime data out of git.

Use the API's course and role checks in every endpoint. Treat imported material and transcripts as untrusted. Keep student projections explicit and create new question versions instead of modifying reviewed content. Preserve prior exam selections when a publication is retired.

Run ./aiuto test after rebuilding. Record observed acceptance evidence in docs/TEST_REPORT.md. Label synthetic inputs and report blocked or unexecuted requirements.
