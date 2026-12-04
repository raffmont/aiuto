# User interface tour

The screenshots show the seeded **synthetic** Computer Architecture course on an isolated verification stack on the reference GPU host. That stack ran PostgreSQL, migration, web with the speech models, maintenance, the avatar generator and the voice converter, but no language model or generation worker, so the Computation page reports those two as not responding and no generated drafts or scored feedback appear. The portrait avatars all derive from one SDXL portrait of an imaginary person: the "uploaded photo" is that portrait uploaded as a picture, and the redrawn ones are made from it. The custom voices were made from speech synthesized with the Kokoro voice `am_onyx`. The drafts titled "Synthetic …" came from uploading `fixtures/mixed.xml`.

To regenerate the images after a UI change, seed an isolated stack and run the capture script. It reads the fixture passwords from a private env file on stdin and does not print them.

```sh
AIUTO_BROWSER_URL=http://localhost:8780 python3 scripts/screenshots.py docs/images < .env
```

The script requires the Python `playwright` package and Chromium. Set `AIUTO_BROWSER_EXECUTABLE` to use an installed Chrome.

## Sign in

![Sign-in page with password form](images/01-sign-in.png)

The sign-in page shows the site name, tagline and logo from **Settings**, and the institutional providers that are configured and enabled. The password form appears while password sign-in is on. When SMTP and password reset are enabled, **Forgot your password?** sends a one-hour reset link to the account's email address. Reset and invitation links open a **Choose a password** form.

## Administrator

Administrators get a top-bar menu with six sections and a dashboard. Each section has its own address (`#/settings`, `#/accounts` and so on), so it can be bookmarked. Review and publication of questions remain with professors. Administrators can open a course's professor workspace from **Courses**.

![Administration dashboard with session, account, question, queue, email, GPU and service metrics](images/02-admin-dashboard.png)

**Dashboard** collects the main figures on one page, refreshed every 20 seconds while it is visible: live and recent sessions, scored answers, students, professors and courses, published and draft questions, the generation queue, email delivery and database size. It also shows GPU memory and utilisation, service heartbeats, spoken-turn latency over the last 24 hours and recent activity.

![Settings with themes, site name, tagline and logo](images/11-admin-settings.png)

**Settings** holds the appearance (theme, site name, tagline), the logo upload, the authentication mode and SMTP email. Stored settings override the `.env` defaults. Password sign-in can be turned off only while an enabled provider is linked to an active administrator. The SMTP password is stored encrypted and never shown again. **Send test** delivers a test message. Email features (password reset, account invitations, staff notifications for generation jobs) can be switched on separately.

**Accounts** lists and filters users by role and status. Administrators create accounts with an optional email address and invitation, edit roles and display names, set passwords, deactivate and reactivate accounts, and link students to courses or professors to additional courses. **Delete permanently** works only for accounts with no recorded activity, led courses, jobs or practice sessions. Otherwise the message lists that history and the account should be deactivated.

![Course avatar and voice selection with a live preview](images/12-admin-course-avatar-voice.png)

**Courses** lists active and, optionally, archived courses. **Details** edits the title, lead professor and additional professors, archives or restores the course, and deletes it permanently only when it has no sources, questions, jobs, sessions or enrolments. **Avatar and voice** chooses the examiner avatar and the English and Italian voices students hear in that course: a Kokoro voice or a custom voice. **Play sample** speaks a short question through the selected avatar so the lip sync can be checked. **Workspace** opens the professor view of the course.

![Avatar studio with the avatar library, the generation form and a stylized character](images/13-admin-avatar-studio.png)

The **Avatar studio** tab manages the avatar library. **Generate an avatar** queues a local SDXL job for a photorealistic, cartoon or stylized 3D portrait from a short description of an imaginary character, with an optional seed. A face detector marks the mouth. The administrator can adjust the mouth position and size by dragging or with sliders and preview the result speaking. **Create an avatar from a picture** uploads a front-facing portrait, which is cropped around the face in a few seconds, or redrawn in the chosen style on the GPU. The administrator must confirm that the person shown agreed. **Create a stylized character** makes a lightweight 3D character instantly, without the GPU. Avatars in use by a course cannot be deleted. Students see an "AI-generated avatar" label next to generated or redrawn portraits and "Photo animated by AI" next to uploaded pictures.

![Voice studio with a custom voice, its samples and base voices](images/16-admin-voice-studio.png)

The **Voice studio** tab creates custom voices from one or more recordings of a consenting speaker, uploaded or recorded in the browser over HTTPS or localhost while reading a suggested text. The detail view plays English and Italian samples, shows the base voices chosen as closest to the speaker and lets the administrator change them and the converter's variation. A voice in use by a course cannot be deleted.

**Moodle integration** has three tabs. **Import and export** uploads Moodle XML into a course as drafts and downloads each course's active publications, with import and export history. **Synchronization** describes the manual exchange procedure and shows the last transfer per course. **APIs** lists the endpoints that scripts can call.

![Computation with GPU, services, queue policy, local models and jobs](images/14-admin-computation.png)

**Computation** shows GPU memory, utilisation and temperature from `nvidia-smi`, the processes using it, and heartbeats from the language model, generation worker, avatar generator, voice converter and speech models. Administrators can pause question and avatar generation, set the avatar steps and image size, release the speech models from memory between sessions, and cancel or reprioritise queued jobs. A list shows which local model files are installed.

**Analytics** has three tabs. **Performance** gives median and 95th-percentile server times for speech synthesis, transcription, answer evaluation and generation, by language and by day. **Usage** shows sessions, active students and answers per day and per course. **Logging** filters the audit log by action prefix, user and course.

## Professor

| Curriculum and objective coverage | Sources |
| --- | --- |
| ![Curriculum tab](images/03-professor-curriculum.png) | ![Sources tab](images/04-professor-sources.png) |

**Curriculum** holds academic years, topics and learning objectives, plus source mapping and enrollment. **Sources** imports PDF, text, Markdown, HTML and Moodle XML files or public HTML by URL. It lists SHA-256 snapshots and flagged Moodle entries.

| Generate | Question bank |
| --- | --- |
| ![Generate tab](images/05-professor-generate.png) | ![Question bank with a version open](images/06-professor-question-bank.png) |

**Generate** queues one job per objective for the selected question types and language. **Question bank** shows each immutable version with its reference answer, options, rubric, cited evidence and verification flags. Approval, rejection, publication, retirement and "Edit as new version" are available here.

![Analytics tab](images/07-professor-analytics.png)

**Analytics** summarises practice sessions by mode, language and state, with turn counts and average totals. **Audit** lists recent course events.

## Student

| Practice setup | Written preview |
| --- | --- |
| ![Start a practice session](images/08-student-practice-setup.png) | ![Published written questions](images/09-student-written-preview.png) |

Students choose training or simulation, English or Italian, the number of questions, and voice or typed answers. **Written preview** shows only question text and choice text. It omits answer keys, fractions and rubrics.

![Typed practice session](images/10-student-typed-practice.png)

![Spoken practice with the course's generated avatar speaking and its AI-generated label](images/15-student-spoken-avatar.png)

In spoken practice the course avatar speaks the question in the course voice, moving its mouth with the audio. Generated portraits carry an "AI-generated avatar" label, uploaded pictures "Photo animated by AI", and a custom voice is announced as a synthetic voice modelled on a real person. **Voice only** hides the avatar.

The examiner listens as soon as it has finished speaking, and the answer ends after a short silence, with no button to press. Students can interrupt the examiner by speaking, or with **Speak now**. **Submit answer** ends an answer at once, **Repeat / resume** repeats the current question (after a reload, it also reconnects), **Pause audio** stops the examiner's voice and **Resume audio** repeats the turn from the start. Saying "repeat" or "stop" (in Italian "ripeti" or "ferma") on its own does the same as the buttons; "repeat the question", "puoi ripetere" and similar short phrasings also work, while an answer that merely contains these words is evaluated. After ten seconds without an answer the page shows "No speech detected" and keeps listening. If the audio relay cannot be reached, the page says "Using recorded answers" and each answer is recorded and uploaded when the student pauses.

Typed practice uses the same published oral prompts, revision checks and local evaluation as voice practice. When the local model is unavailable, the answer is rejected with HTTP 503 and the question stays open for another attempt.
