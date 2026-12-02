# User interface tour

The screenshots show the seeded **synthetic** Computer Architecture course on a CPU-only verification stack. That stack ran PostgreSQL, migration, web and maintenance with no language, speech-recognition or speech-synthesis model. Model-dependent results such as generated drafts, spoken audio and scored feedback do not appear. The drafts titled "Synthetic …" came from uploading `fixtures/mixed.xml`.

To regenerate the images after a UI change, seed an isolated stack and run the capture script. It reads the fixture passwords from a private env file on stdin and does not print them.

```sh
AIUTO_BROWSER_URL=http://localhost:8780 python3 scripts/screenshots.py docs/images < .env
```

The script requires the Python `playwright` package and Chromium. Set `AIUTO_BROWSER_EXECUTABLE` to use an installed Chrome.

## Sign in

![Sign-in page with password form](images/01-sign-in.png)

The sign-in page shows the configured brand, tagline and any enabled institutional providers. The password form appears while `AIUTO_PASSWORD_LOGIN=true`.

## Administrator

![Account and course administration](images/02-administration.png)

Administrators manage accounts (display name, role, password or SSO-only, deactivation), courses, lead professors and additional professors. They also see the course workspace. Review and publication actions remain with professors.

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

Typed practice uses the same published oral prompts, revision checks and local evaluation as voice practice. When the local model is unavailable, the answer is rejected with HTTP 503 and the question stays open for another attempt.
