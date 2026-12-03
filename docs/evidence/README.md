# Synthetic acceptance evidence

- The bank log records the protected course workflows and an authorized public URL import. The local generation log records one canceled job and five local model drafts, including review flags.
- The voice log records English training and Italian simulation using synthetic waveform input. No transcript text is included.
- The baseline and tuned benchmark files each contain 30 server timing records per language and a summary. They repeat one synthetic answer per language and are suitable for timing only. GPU telemetry for the tuned run is sampled at one-second intervals.
- The Moodle result comes from Moodle 4.5.4's native importer in an isolated database and network. The browser results use Chromium's synthetic microphone.
- The soak files contain the session milestones and 1,260 one-second host GPU samples. The host telemetry includes overlapping benchmark activity.
- The verification file records the separate grounding and ambiguity decisions for deliberately defective synthetic questions. The recovery result records the restored active publication count.
- Files prefixed with `alignment-` contain fresh synthetic evidence for the implementation refinement. Browser results use the real API for exam starts and controls, a synthetic microphone, and stub speech and answer responses. Bank and review results use the real API and a disposable database. See the candidate and environment details in the [acceptance report](../TEST_REPORT.md).
- Files prefixed with `review-` record the 2 December review: the CPU-only test log and API probe from an isolated stack without model files, the target upgrade with a database-free model check, and `review-voice-gpu.jsonl` from the synthetic voice smoke check on the redeployed GPU image.
- Files prefixed with `harness-` record the 3 December harness run on the isolated CPU project `aiuto-review`: the test log, the 22-step browser walkthrough, the API load and admission check, the fake-microphone rehearsal (not FR-14 evidence) and the Moodle native import with re-export comparison. No model files were present, so model-dependent steps record HTTP 503.
