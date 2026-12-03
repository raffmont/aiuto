# Application programming interfaces

AIuto exposes a same-origin HTTP API under `/api`. The shipped application uses it for browser workflows. Interactive OpenAPI, Swagger and ReDoc routes are disabled. The route modules and their input models define the precise request and response contracts.

## Authentication and authorisation

Password login accepts JSON with `username` and `password` at `POST /api/login`, requires an `Origin` listed in `AIUTO_ORIGIN`, and returns identity data and a CSRF token. The server issues the HttpOnly `aiuto_session` cookie. Institutional OpenID Connect uses `POST /api/sso/{provider}/start` and `GET /api/sso/{provider}/callback`. After either sign-in method, `GET /api/me` returns the signed-in identity and CSRF token. Authenticated mutations require the session cookie, the configured origin and an `X-CSRF-Token` header. `POST /api/logout` ends the current session.

| Endpoint | Scope |
| --- | --- |
| `GET /api/health`, `GET /api/site`, `GET /api/branding/logo` | Public health, site settings and optional institutional logo |
| `GET /api/accounts`, `POST /api/accounts` | Administrator account directory and creation |
| `GET /api/accounts/{uid}`, `PUT /api/accounts/{uid}`, `DELETE /api/accounts/{uid}` | Administrator account detail, update and deactivation |
| `GET /api/courses`, `GET /api/courses/{cid}` | Active courses visible to the caller. Students receive only ID, title and synthetic flag. Administrator responses include the lead and additional professor IDs |
| `POST /api/courses`, `PUT /api/courses/{cid}`, `DELETE /api/courses/{cid}` | Create or update a course, and archive it as administrator |
| `POST /api/courses/{cid}/enrollments` | Enrol a student by username as a course writer |
| `GET /api/courses/{cid}/dashboard` | Course curriculum, question bank, jobs, analytics and audit for authorised staff |

Account records returned to administrators include `id`, `username`, `display_name`, `role`, and `disabled`. A display name is optional and need not be unique. For an update, omitting `display_name` preserves it and passing JSON `null` clears it. Password material is omitted from account responses.

For course creation or update, send `title`, the lead account ID as `owner`, and an optional `professor_ids` array for additional professors. The administrator resolves people from the account directory. On update, an explicit empty array removes the additional assignments. Professors can create their own courses and edit titles where authorised. Teaching-team assignments remain an administrator operation.

## Curriculum, questions, and exchange

All paths in this table are relative to `/api/courses/{cid}`.

| Method and path | Function |
| --- | --- |
| `POST /structure/{kind}`, `PUT /structure/{kind}/{rid}` | Create and rename years, topics or objectives |
| `PUT /objectives/{oid}/sources` | Set the source IDs supporting an objective |
| `POST /sources`, `POST /sources/url`, `GET /sources/{sid}` | Upload a file, capture public HTML, or read a staff source record |
| `POST /generation`, `POST /jobs/{jid}/cancel` | Queue and cancel generation |
| `POST /versions`, `POST /versions/{vid}/action` | Create an immutable version or act on it. Review and publication actions require a professor |
| `GET /written`, `GET /moodle.xml` | Read the written preview or download the active publication export as authorised staff |

The file endpoint takes multipart `file`, optional `scope_only`, and optional `language`, which defaults to `en` for Moodle XML imports. Teaching uploads are limited to 50 MiB per file. PDF import accepts unencrypted files of up to 600 pages and 1,500,000 extracted characters. HTML, plain text, and Markdown sources retain a 600,000-character limit, and plain text and Markdown must be UTF-8. Moodle XML entries that cannot be converted are returned in `flagged` with a reason instead of failing the whole upload. A written preview exposes question text and choice text without model answers, fractions or marking rubrics. Moodle exports are staff-only because they carry marking information. Unreadable files return 422 with a reason, for example a damaged PDF or text that is not UTF-8. Moodle questions that fail validation are listed under `flagged` with the reason and original XML instead of failing the whole import.

## Practice and personal data

Students create practice sessions with `POST /api/courses/{cid}/exams` and resume them through `GET /api/exams/active` or `GET /api/exams/{eid}`. Use `POST /api/exams/{eid}/control` for state transitions. Voice clients request `GET /api/exams/{eid}/speech/{revision}`, which returns WAV or 503 when local speech synthesis is unavailable, and submit raw audio bytes to `POST /api/exams/{eid}/answer?revision=…`. Typed answers use `POST /api/exams/{eid}/text-answer` with `revision` and `text`. Write operations that advance the exam validate the relevant state and revision. A failed local evaluation returns 503 and restores the turn so the same answer can be resubmitted. If local speech synthesis is unavailable, the speech route returns 503 with a hint to read the question or switch to typed answers; the session state is unchanged.

`GET /api/exams/policy` describes student transcript policy. Signed-in users can download their data through `GET /api/privacy/export`. Students may withdraw retained answers for an individual session using `DELETE /api/exams/{eid}/transcripts`, or across their sessions using `DELETE /api/privacy/transcripts`.

Errors carry a JSON `detail` field. Typical statuses are 401 for a missing or expired session, 403 for denied roles or request tokens, 404 for inaccessible records, 409 for conflicting state, 413 for a size limit, 422 for invalid input, and 503 when local evaluation or speech synthesis is unavailable.
