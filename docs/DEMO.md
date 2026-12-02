# AIuto demonstration

1. Start and seed using the README. Use the loopback URL or open the SSH tunnel before visiting the site.
Screenshots of each step are in [Getting started](getting_started.md).

2. Sign in as professor and open Computer Architecture. Inspect the academic year, topic, mapped objective and source coverage. The syllabus is marked as scope only.
3. In Sources, upload fixtures/mixed.xml. Four supported entries become drafts and the matching entry appears as flagged.
4. In Generate, select the objective and all five question types. Wait for the worker and open the resulting drafts in Question bank. Examine source passages, flags, and rubric weight. For true/false drafts, check the keyed option against the source. When the draft lacks a matching cited verdict, record your source-based validation in Review rationale before approval.
5. Approve a reviewed draft, entering a rationale if requested, then publish. Export the active Moodle bank. Sign in as student and switch to Written preview to inspect the student view.
6. Start English Training and say an answer after the question. Observe spoken feedback after the turn. Start Italian Simulation and observe feedback at the end. Use Speak now to interrupt playback and Repeat / resume after reconnecting.
7. Sign back in as professor and inspect Analytics and Audit. The auditor can read course evidence and audit events independently.

All seed material is synthetic. Scores are for formative practice.

## Independent rating input

Collect ratings from an independent human reviewer on a set of paired model and human assessments. Give each response a non-identifying sample ID. Run the calibration command with a UTF-8 CSV using these headers.

~~~text
sample_id,human_ordinal,model_ordinal,human_score,model_score,unsupported_claims,claims_reviewed
~~~

Run ./aiuto calibrate ratings.csv --levels 5 for ordinal ratings from 0 to 4 and numeric ratings from 0 to 100. The report includes sample size, quadratic weighted kappa, MAE, and the fraction of independently reviewed claims marked unsupported. Keep the source ratings private. An undefined metric is returned as null.
