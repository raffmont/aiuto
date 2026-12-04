# Application programming interfaces

AIuto exposes a same-origin HTTP API under `/api`. The shipped application uses it for browser workflows. Interactive OpenAPI, Swagger and ReDoc routes are disabled. The route modules and their input models define the precise request and response contracts.

## Authentication and authorisation

Password login accepts JSON with `username` and `password` at `POST /api/login`, requires an `Origin` listed in `AIUTO_ORIGIN`, and returns identity data and a CSRF token. The server issues the HttpOnly `aiuto_session` cookie. Institutional OpenID Connect uses `POST /api/sso/{provider}/start` and `GET /api/sso/{provider}/callback`. After either sign-in method, `GET /api/me` returns the signed-in identity and CSRF token. Authenticated mutations require the session cookie, the configured origin and an `X-CSRF-Token` header. `POST /api/logout` ends the current session.

| Endpoint | Scope |
| --- | --- |
| `GET /api/health`, `GET /api/site`, `GET /api/branding/logo` | Public health, site settings and optional institutional logo |
| `GET /api/accounts`, `POST /api/accounts` | Administrator account directory and creation |
| `GET /api/accounts/{uid}`, `PUT /api/accounts/{uid}`, `DELETE /api/accounts/{uid}` | Administrator account detail, update and deactivation |
| `DELETE /api/accounts/{uid}/record` | Permanent deletion of an account with no recorded activity. 409 lists the history otherwise |
| `POST /api/accounts/{uid}/invite` | Email an invitation link to set the password |
| `GET /api/accounts/{uid}/courses`, `PUT /api/accounts/{uid}/courses` | A student's enrolments or a professor's additional courses, set with `course_ids` |
| `POST /api/password/forgot`, `POST /api/password/reset` | Request a reset link by username or email (same answer whether or not the account exists), and set a password with a reset or invitation `token`. 410 for an expired or used link |
| `GET /api/courses`, `GET /api/courses/{cid}` | Active courses visible to the caller. Students receive only ID, title and synthetic flag. Administrator responses include the lead and additional professor IDs |
| `POST /api/courses`, `PUT /api/courses/{cid}`, `DELETE /api/courses/{cid}` | Create or update a course, and archive it as administrator |
| `POST /api/courses/{cid}/enrollments` | Enrol a student by username as a course writer |
| `GET /api/courses/{cid}/dashboard` | Course curriculum, question bank, jobs, analytics and audit for authorised staff |

Account records returned to administrators include `id`, `username`, `display_name`, `email`, `role`, and `disabled`. Creating an account with `invite: true` emails an invitation when SMTP and invitations are enabled. A display name is optional and need not be unique. For an update, omitting `display_name` preserves it and passing JSON `null` clears it. Password material is omitted from account responses.

For course creation or update, send `title`, the lead account ID as `owner`, and an optional `professor_ids` array for additional professors. The administrator resolves people from the account directory. On update, an explicit empty array removes the additional assignments. Professors can create their own courses and edit titles where authorised. Teaching-team assignments remain an administrator operation.

## Administration console

These routes require the administrator role.

| Method and path | Function |
| --- | --- |
| `GET /api/admin/dashboard` | Session, account, course, question, queue, email and database figures, GPU status, service heartbeats, latency and recent activity |
| `GET /api/admin/settings`, `PUT /api/admin/settings/{section}` | Read and save `appearance`, `auth`, `smtp`, `email` or `computation`. The body is `{values}`; for `smtp` it can add `password` or `clear_password`. The SMTP password is never returned |
| `POST /api/admin/settings/logo`, `DELETE /api/admin/settings/logo` | Upload (multipart `file`, PNG, WebP or JPEG up to 1 MiB) or remove the logo |
| `POST /api/admin/settings/smtp/test` | Send a test message to `recipient` |
| `GET /api/admin/courses`, `POST /api/admin/courses/{cid}/restore`, `DELETE /api/admin/courses/{cid}/record` | Course list with counts, restore an archived course, and permanently delete a course with no history |
| `GET /api/admin/moodle` | Moodle import and export history per course |
| `GET /api/admin/computation` | GPU, services, queue policy, installed model files and jobs |
| `POST /api/admin/computation/jobs/{jid}/cancel`, `POST /api/admin/computation/jobs/{jid}/priority` | Cancel a pending job, or set a queued job's `priority` (−10 to 10) |
| `POST /api/admin/computation/speech/release` | Unload the speech models from the web process when no spoken session is live |
| `GET /api/admin/analytics/performance?days=`, `GET /api/admin/analytics/usage?days=`, `GET /api/admin/analytics/logs` | Operation timings, usage per day and course, and the audit log filtered by `action`, `username` and `course` |
| `GET /api/admin/avatars`, `POST /api/admin/avatars/procedural`, `POST /api/admin/avatars/generate` | Avatar library, create a stylized character, or queue an SDXL portrait with `name`, `style` (`photorealistic`, `cartoon` or `stylized`), `description` and optional `seed` |
| `POST /api/admin/avatars/upload` | Multipart: `file` (JPEG, PNG or WebP, up to 10 MiB), `name`, `style`, `redraw` (redraw with SDXL in the style), optional `description` and `subject`, and `consent=true`. Queues an avatar job and returns the pending avatar |
| `PUT /api/admin/avatars/{aid}`, `POST /api/admin/avatars/{aid}/retry`, `DELETE /api/admin/avatars/{aid}` | Rename, recalibrate the mouth of a portrait or change a character's colours; retry a failed generation or upload; delete an unused avatar |
| `GET /api/admin/voices`, `POST /api/admin/voices/preview` | Installed Kokoro voices per course language plus custom voices (`custom:<id>`, listed under both languages and in `custom` with their details and courses), and a WAV sample of `voice` in `language` |
| `POST /api/admin/voices/custom` | Multipart: one to ten speech samples as `files`, `name`, `speaker` and `consent=true`. Returns the custom voice with its chosen `base_en` and `base_it`; 422 with less than 10 s of speech, 503 when the voice converter is unavailable |
| `PUT /api/admin/voices/custom/{vid}`, `DELETE /api/admin/voices/custom/{vid}` | Rename a custom voice, change its base voices or `tau` (0.1–1); delete it when no active course uses it |
| `PUT /api/admin/courses/{cid}/presentation` | Set a course's `avatar_id`, `voice_en` and `voice_it` (a Kokoro voice, `custom:<id>` or null for the default) |

`GET /api/courses/{cid}/presentation` returns a course's avatar, with its `label` (`generated` or `animated`), its voices and `custom_voice` flags per language, to anyone who can open the course. `GET /api/avatars/{aid}/image` serves a generated or uploaded portrait as WebP. Students receive it only for an avatar used by a course they are enrolled in.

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

Students create practice sessions with `POST /api/courses/{cid}/exams` and resume them through `GET /api/exams/active` or `GET /api/exams/{eid}`. Use `POST /api/exams/{eid}/control` for state transitions.

Spoken sessions stream over WebRTC. `GET /api/exams/{eid}/live` returns the browser's `RTCConfiguration` (relay only, with TURN credentials valid for four hours), the end-of-answer silence and whether barge-in is enabled, or 503 with the reason and fix when the streaming examiner cannot run (relay secret missing, speech models missing, `AIUTO_VOICE_TRANSPORT=http`). `POST /api/exams/{eid}/live` takes `{sdp, type: "offer"}` with all ICE candidates and returns the server's answer; a second offer for the same session replaces the earlier call. `DELETE /api/exams/{eid}/live` ends the call. All three accept only the student who owns the session and require the CSRF token for POST and DELETE. On the data channel the browser sends JSON commands `{"type": "sync" | "interrupt" | "submit" | "pause"}`; other messages are ignored. The server sends `{"type": "exam", "exam": …}` (the same student view as the HTTP routes), `activity` (`speaking`, `listening`, `transcribing`, `evaluating`, `idle`), `notice`, `error` (for example when speech synthesis is unavailable) and `timing` (`response_ms`, from the estimated end of the answer to the first examiner audio sent). After using an HTTP control, send `sync` so the call follows the new revision.

When the streaming examiner is unavailable, voice clients request `GET /api/exams/{eid}/speech/{revision}`, which returns WAV or 503 when local speech synthesis is unavailable, and submit raw audio bytes to `POST /api/exams/{eid}/answer?revision=…`. Typed answers use `POST /api/exams/{eid}/text-answer` with `revision` and `text`. Write operations that advance the exam validate the relevant state and revision. A failed local evaluation returns 503 and restores the turn so the same answer can be resubmitted. If local speech synthesis is unavailable, the speech route returns 503 with a hint to read the question or switch to typed answers; the session state is unchanged.

`GET /api/exams/policy` describes student transcript policy. Signed-in users can download their data through `GET /api/privacy/export`. Students may withdraw retained answers for an individual session using `DELETE /api/exams/{eid}/transcripts`, or across their sessions using `DELETE /api/privacy/transcripts`.

Errors carry a JSON `detail` field. Typical statuses are 401 for a missing or expired session, 403 for denied roles or request tokens, 404 for inaccessible records, 409 for conflicting state, 413 for a size limit, 422 for invalid input, and 503 when local evaluation, speech synthesis or the voice pack is unavailable. Saving a course voice or requesting a voice preview without the installed voice pack returns 503 with the command to install it.
