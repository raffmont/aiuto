# Getting started with AIuto

AIuto supports formative assessment in English and Italian. A course team defines learning objectives, curates evidence, and reviews questions. Students use the published material to practise and obtain feedback. Institutional grading and academic decisions remain the responsibility of the teaching team.

## Prepare a demonstration

Follow [Installation](installation.md) to start the Compose stack and run `./aiuto seed` in a demonstration environment. Open the configured origin, which defaults to `http://localhost:8780`. The seed creates a synthetic Computer Architecture course and four demonstration accounts. The corresponding passwords are stored in the deployment’s private `.env`.

| Username | Demonstration responsibility |
| --- | --- |
| `admin` | Manage accounts, courses, and teaching assignments |
| `professor` | Curate teaching resources, manage enrolments, and review questions |
| `student` | Preview written questions and complete practice sessions |
| `auditor` | Inspect course records, analytics, and the audit trail |

![Sign-in page with the default Parthenope theme](images/01-sign-in.png)

## Set up the course team

Sign in as an administrator. The **Dashboard** opens first. Under **Accounts**, create the professor and student accounts, with an optional display name and email address. With SMTP configured under **Settings**, tick **Email an invitation** so people choose their own password. Use **Course enrollments** on a student's account to enrol them.

Under **Courses**, select **New course**, or search by title and select **Manage**. Choose one lead professor and, where appropriate, additional professors, then save. Assigned professors find the course in their own course selector.

In the course's **Avatar and voice** tab, choose the examiner avatar and the English and Italian voices, and select **Play sample** to hear and see them. To create a new avatar, open **Avatar studio**: describe an imaginary character and choose a style to generate a portrait on the GPU, upload a portrait of a consenting person, or create a stylized 3D character instantly. To give a course the voice of a real speaker, open **Voice studio**, upload or record 30 to 60 seconds of their speech, confirm their consent and choose the new voice in the course's **Avatar and voice** tab.

![Administration dashboard](images/02-admin-dashboard.png)

| Course avatar and voices | Avatar studio |
| --- | --- |
| ![Avatar and voice tab with avatar choices, voices and a preview](images/12-admin-course-avatar-voice.png) | ![Avatar studio with the library and the generation form](images/13-admin-avatar-studio.png) |

## Prepare and publish material

As an assigned professor, open **Curriculum** and define academic years, topics, and learning objectives. Import teaching material in **Sources**, then map the relevant sources to each objective. PDF imports require readable text. They accept up to 600 pages, 1,500,000 extracted characters, and 50 MiB per file. A source marked **Syllabus scope only** can document course boundaries. Generation draws on mapped teaching evidence. In **Generate**, choose an objective, language and question types. In **Question bank**, inspect the draft, its cited passages and its answer or rubric. Approve a reviewed version, then publish it.

| Curriculum and objective coverage | Sources |
| --- | --- |
| ![Curriculum tab with year, topic and mapped objective](images/03-professor-curriculum.png) | ![Sources tab with upload, URL import and Moodle import results](images/04-professor-sources.png) |
| **Generate** | **Question bank** |
| ![Generation form with objective, language and question types](images/05-professor-generate.png) | ![Question detail with reference answer, rubric, evidence and review flags](images/06-professor-question-bank.png) |

**Analytics** summarises sessions, turns and average scores by mode and language.

![Analytics tab for the synthetic course](images/07-professor-analytics.png)

Enrol a student by username in the course. The student can inspect **Written preview**, whose choices exclude marking fractions and model answers, or start a practice session using a microphone or typed answers. Training returns feedback during practice. Simulation releases feedback after completion.

| Practice setup | Written preview | Typed practice |
| --- | --- | --- |
| ![Practice setup with mode, language, length and answer method](images/08-student-practice-setup.png) | ![Written preview without answers or fractions](images/09-student-written-preview.png) | ![Typed practice turn](images/10-student-typed-practice.png) |
 For a guided synthetic scenario, see the [demonstration](DEMO.md).
