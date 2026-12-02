# Artificial intelligence in formative assessment

AIuto runs its inference stack locally. Qwen3-8B serves question generation, review and answer evaluation through an internal llama.cpp endpoint. Faster-Whisper transcribes speech with local voice activity detection, and Kokoro synthesises WAV audio for English and Italian playback. The deployment pins model assets and verifies their checksums during explicit [installation](installation.md).

## Evidence and judgement

Generation starts from a learning objective and its mapped teaching material. The worker supplies the first 1,600 characters from up to four eligible sources, excluding resources marked syllabus scope only. The model returns structured question content. The application validates that structure, checks exact quotations against saved teaching material, and flags normalised exact duplicates. Separate model calls assess grounding and ambiguity. For true/false drafts, an independent model check evaluates the statement against supplied evidence without receiving the proposed key. A matching verdict requires an exact citation connected to the draft’s evidence.

These checks support academic review. A professor evaluates the question, solution, difficulty, and alignment with the intended learning objective. The review workflow requires a rationale for approval when specified review signals are absent or indicate a concern. Reviewed question content is immutable. A revision creates a new version, and publication exposes a selected approved version.

## Practice feedback

The practice session selects active publications and pins the chosen version IDs. Typed and transcribed answers use the same local formative evaluation. The application validates criterion scores against the rubric and calculates the total. A clarification can return the learner to the question without generating a score. Training and simulation differ in when students can see feedback. A malformed, truncated or out-of-bounds evaluation response is retried once; a second failure leaves the turn open and reports that local evaluation is unavailable.

Raw audio is processed in memory. Retaining typed or transcribed answer text requires a positive retention setting and separate student consent. Scores and feedback are separate records and may contain information from a response. See [Configuration](configuration.md) for retention controls.

## Evaluation of the system

A model verdict reflects the supplied evidence and can be affected by limited context, transcription quality, reasoning errors or prompt interference. Review bilingual samples with qualified assessors and distinguish synthetic timing trials from evidence of educational validity. `./aiuto benchmark` records server timing for synthetic voice workflows. `./aiuto calibrate` summarises paired human and model ratings from a private CSV, as described in the [demonstration](DEMO.md). Consult the [test report](TEST_REPORT.md) for the scope of observed checks and the [runtime license inventory](LICENSES.md) for provenance.
