# AIuto acceptance report

Target checked on 2 December 2026 in Europe/Rome. The host ran Ubuntu 24.04.4 LTS x86-64, Docker Engine 29.5.2, Compose 5.1.4 and an RTX 4080 SUPER with 16,376 MiB VRAM. All assessment content and automated audio in the run were synthetic. PASS means the stated evidence was observed. FAIL means a check ran and missed its criterion. BLOCKED means a required external input was unavailable. NOT_TESTED means the check was not executed.

| ID | Status | Observed evidence |
| --- | --- | --- |
| FR-01 | PASS | Separate professor ownership, student enrollment, and auditor write-denial checks. |
| FR-02 | PASS | Created, renamed, and reloaded a course, year, topic, and objective in the fresh-checkout database. |
| FR-03 | PASS | Imported public Example Domain HTML (HTTP 200), uploaded HTML, Markdown and PDF, and checked UTF-8 text extraction. Sources persist immutable snapshots with SHA-256. |
| FR-04 | PASS | Mixed fixture imported four supported questions and flagged the matching question. Semantic round-trip matched. |
| FR-05 | PASS | Updated the mapped sources and reloaded the objective and coverage view. |
| FR-06 | PASS | CUDA llama.cpp produced five drafts in job 4. Each had a weighted rubric and exact source evidence. All remained drafts. |
| FR-07 | PASS | Job 4 produced oral, single, multiple, true/false and essay drafts. Validation rejected out-of-range rubric weights and inconsistent option sets. |
| FR-08 | PASS | Separate exact evidence, grounding, ambiguity and duplicate flags appeared. Draft 20 duplicated draft 19 and was flagged. Defective fixtures independently flagged an unsupported answer and an ambiguous pronoun. The verifier remains advisory. |
| FR-09 | PASS | Tests approved a reviewed draft, created a child version, rejected the child, and verified the parent export. |
| FR-10 | PASS | Draft and rejected version publication were denied. Retirement removed the version from new student results. Database tests confirmed it preserved an existing session selection and blocked changes to approved content. |
| FR-11 | PASS | Local semantic round-trip passed. A disposable Moodle 4.5.4 instance imported all 12 published seed items. Native type counts were six essays (including converted oral items), four multiple-choice items, and two true/false items. |
| FR-12 | PASS | Student written API returned eight published fixture questions with a field allowlist. Chromium displayed the questions. |
| FR-13 | PASS | Chromium launched English training and Italian simulation using a synthetic microphone device. |
| FR-14 | BLOCKED | Local question playback, spoken synthetic answers and clarifications, model evaluation and spoken feedback were verified in both languages. A person using a physical microphone in each language is required for the specified acceptance evidence. |
| FR-15 | PASS | Synthetic silent audio returned the listening state. Repeat invalidated prior speech revisions. Chromium reconnected to a persisted session, interrupted playback, and stopped both language sessions. |
| FR-16 | PASS | Known total 75/100; rejected a score above its weight, a negative score, a Boolean, and extra score fields. Local model output was also scored in both languages. |
| FR-17 | PASS | English training disclosed feedback in the active turn. Italian simulation hid it through follow-up and disclosed it at finish. |
| FR-18 | PASS | Chromium displayed the avatar in training and hid it for voice-only simulation. |
| FR-19 | PASS | Professor dashboard reads authorized formative activity and audit records. |
| FR-20 | PASS | Worker logs show the five-step job and cancellation. Database tests confirmed that a queued generation step yields to live evaluation and picks the highest-priority eligible job. |
| FR-21 | PASS | Docker Compose built and started on the target. An independent Git checkout built and passed web/database, fixture, and course workflows against a fresh PostgreSQL volume. |
| NF-01 | PASS | llama.cpp, Faster-Whisper and Kokoro ran using checksum-verified local weights. Database and model ports are private. |
| NF-02 | PASS | Runtime and model inventory records licenses and the NVIDIA exception. |
| NF-03 | PASS | One synthetic English training session stayed active for 1,200.02 seconds and finished with four scored turns, including follow-ups. Host GPU sampling ran throughout the session. |
| NF-06 | PASS | Cross-course and role denials, invalid CSRF token, private URL and XML DTD rejection, plain-text rendering, and .env mode 0600. |
| NF-07 | PASS | Under the default policy, four scored turns retained zero transcripts. With consent and a one-day setting, four scored turns retained transcripts with expiry timestamps. Student deletion cleared all four. The deployed setting was restored to zero. |
| NF-08 | PASS | Chromium recognized the SSH-tunneled localhost URL as secure. Only the web port is published on host loopback. |
| NF-09 | PASS | Browser showed the synthetic course label and formative-only footer. |
| NF-11 | PASS | Browser smoke verified keyboard access to Skip to content, navigation labels, written preview and both examination entry points. |
| NF-12 | PASS | Image digests, Python and npm locks, and model checksums were verified. A PostgreSQL dump restored into an isolated database with all 12 active fixture publications. |

## SHOULD targets

- NF-04. The tuned server benchmark processed 30 synthetic turns per language. Median / p95 were 1.284 / 1.390 s in English and 1.434 / 1.928 s in Italian. The GPU peak was 8,966 MiB. The server measurements cover transcription, model evaluation and speech synthesis. The benchmark preceded the final clarification and empty-coaching fixes. The benchmark excludes browser capture, network transfer, and time to audible playback. One Chromium interrupt check transitioned the audio element to paused in 0.4 ms. The full browser response latency and physical audio-stop timing remain unverified.
- NF-05. Two- and four-session targets are untested. This prototype limits simultaneous oral sessions to one.
- NF-10. No independent human ratings were available. Weighted kappa, MAE and independent unsupported-claim rate remain unmeasured.

Full formal acceptance requires resolution of the outstanding SHALL checks. See [raw synthetic evidence](evidence/README.md).

## Privacy, accessibility, academic SSO, and branding

Checked on 2 December 2026 in Europe/Rome using Docker Desktop on macOS and an isolated PostgreSQL volume. The account, signing keys, provider settings, course, and answers were synthetic. Verification started the web, migration, database, and maintenance services without GPU or model containers.

| Check | Status | Observed evidence |
| --- | --- | --- |
| Compose build and suite | PASS | Rebuilt the shared image, started the test services, seeded fixtures, and ran `./aiuto test`. All 12 tests passed. The frontend type check and production build passed. |
| Database upgrade | PASS | Applied migration 003 to a separate database at schema version 002. An existing oral session retained voice mode. The seed marker was backfilled, and the fixture seed remained idempotent after its audit record expired. |
| Academic sign-in | PASS | Synthetic RSA-signed ID tokens validated both providers and rejected mismatched issuer, audience, tenant or domain, nonce, expiry, and signing algorithm. A simulated callback verified PKCE setup, rejected a different browser and replay, and issued a role-scoped session for the linked student. The operator CLI created, linked, unlinked, disabled, and re-enabled a synthetic account. Password sign-in returned 403 when disabled. |
| Privacy and retention | PASS | Anonymous export returned 401. The signed-in export downloaded as JSON. With consent, a synthetic typed answer appeared in the export. Withdrawal required CSRF and removed the answer text while preserving the scored feedback. Retention removed aged practice rows, dependent rows, and aged audit entries. |
| Keyboard and reflow | PASS | Chromium at 320 CSS pixels showed no page-wide horizontal scroll on sign-in, the student workspace, and typed practice. Keyboard activation moved focus to main content and then to the practice prompt. The typed session started and stopped without using the microphone or playing audio. The privacy notice, export, and sign-out were usable. |
| Typed answer evaluation | PASS | A synthetic answer reached the shared evaluation path with a stub scorer, returned formative feedback, and rejected a stale retry. |
| Branding | PASS | Chromium loaded the Parthenope-inspired default and rendered custom name and tagline with the alternate themes. Sampled masthead and sign-in button text met 4.5:1 contrast in those themes. The API served a synthetic local logo fixture with the configured image media type. |
| Live academic tenant sign-in | BLOCKED | No authorized Microsoft Entra or Google Workspace tenant registration or test accounts were available. Live consent, provider policy, and HTTPS callback behavior remain unverified. |
| Full accessibility conformance | NOT_TESTED | A complete WCAG 2.2 AA audit, screen-reader walkthrough, forced-colors test, and review of imported content remain outstanding. |
| Model and physical microphone regression | NOT_TESTED | The GPU and model stack was outside this local verification run. The typed-answer calculation used a stub scorer. |
| Institutional GDPR review | BLOCKED | Controller approval of processing purposes, notices, rights procedures, retention and backup policies, and applicable provider agreements or impact assessments requires the institution’s participation. |

## Deployment verification

Deployed on 2 December 2026 in Europe/Rome to `193.205.230.76:/home/rmontella/devel/aiuto`. A restricted pre-deployment database archive passed `pg_restore --list`, and the prior image was tagged for rollback. The running database advanced from migration 002 to 003. Compose reported the web, PostgreSQL and local model services healthy, and the worker and maintenance service running. The app returned HTTP 200 on the server’s loopback socket. All 12 tests passed again on the deployed image.

A synthetic student signed in, read the synthetic course’s written projection, downloaded the protected JSON export, and signed out. A live local-model smoke benchmark completed one synthetic turn in English and one in Italian, covering transcription, evaluation and speech synthesis. The observed server times were 2,472 ms and 1,282 ms, respectively. Physical microphone testing and the full accessibility audit were outside this deployment check. Microsoft and Google tenant settings and institution-specific privacy notice links were unset on the deployed host.

## Administrator and teaching-upload release on Rainbow

The 2 December 2026 release was built on Rainbow from the deployed baseline plus the administrator and upload changes. The local workspace has no Git metadata and contains separate question-bank and student changes. Those changes were excluded from the release. The isolated Rainbow test project used a separate PostgreSQL database and synthetic fixtures.

### Account and course administration

Chromium and HTTP checks covered creating, listing, editing, deactivating, and reactivating synthetic accounts, preserving roles during edit, resetting passwords, and revoking a deactivated account’s session. The checks exercised course creation, reads, title changes, lead and additional professor assignments, lead transfer, and archiving. A former lead lost course access after transfer. A student received only the course ID, title, and synthetic flag. Role and CSRF checks rejected unauthorized requests. A live synthetic practice session blocked archive and account deactivation. After it stopped, archiving hid the course and the student’s personal data export still contained the practice record. A database check confirmed the archived course retained its source, publication, pinned exam question, and archive audit entry.

### Teaching-material upload limit

Synthetic UTF-8 uploads at 9 MiB and exactly 50 MiB succeeded, and extracted text matched the submitted text. A 50 MiB plus one byte file and an oversized chunked multipart request each returned HTTP 413. Chromium displayed the 50 MiB limit in the Sources form. Large PDF, HTML, and Moodle XML extraction was outside this check.

### Deployment on Rainbow

A private pre-deployment database archive passed `pg_restore --list`, and the preceding application image was tagged `aiuto-app:rollback-li5UMQ`. PostgreSQL and the local language-model service kept their running containers. The database advanced from migration 003 to 004. The deployed image was `sha256:dd6b0e3f31b511b14680b4c15cc622364d7b3d539feb0280540ce6d119f2a0eb`. The app’s loopback health endpoint returned HTTP 200 and its site settings reported 50 MiB. All 12 tests in `./aiuto test` passed on the isolated release candidate and again after deployment. The local workspace’s frontend build and its separate 13-test isolated suite also passed. Synthetic account, course, and upload mutations ran in the isolated stack. Live inference, institutional sign-in, and third-party reverse proxies were outside this release check.
