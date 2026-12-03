# Architecture and trust boundaries

The [diagrams and schemas](diagrams.md) page shows the Compose topology, the data model, the question lifecycle, the practice-session state machine, and the evaluation and generation sequences.

FastAPI serves the React/TypeScript build and API at one browser origin. PostgreSQL persists account sessions, enrollment, source versions, objective mappings, question versions, publications, audit events, jobs, and exam state. A Compose migration service applies the SQL files in a transaction. The database and llama.cpp run on an internal network and have no published ports. The application additionally has an egress network for public HTML import.

```mermaid
flowchart LR
  browser["Browser<br/>React UI, microphone, playback"]
  subgraph host["Docker host (AIUTO_BIND:AIUTO_PORT, default 127.0.0.1)"]
    subgraph private["private network (internal, no egress)"]
      web["web<br/>FastAPI + built UI<br/>Faster-Whisper, Kokoro"]
      worker["worker<br/>generation queue"]
      maintenance["maintenance<br/>retention sweep every 30 s"]
      migrate["migrate<br/>SQL migrations (one-shot)"]
      llm["llm<br/>llama.cpp, Qwen3-8B (GPU)"]
      db[("db<br/>PostgreSQL 17<br/>named volume")]
    end
    models[/".models (read-only)"/]
  end
  internet(("Public HTML<br/>source import"))
  idp(("Entra ID /<br/>Google Workspace"))
  browser -- "HTTPS proxy or SSH tunnel" --> web
  web --> db
  worker --> db
  maintenance --> db
  migrate --> db
  web -- "evaluate" --> llm
  worker -- "generate, verify" --> llm
  models -.-> llm
  models -.-> web
  web -- "imports network: URL import (public IPs only)" --> internet
  web -- "imports network: OIDC code exchange" --> idp
```

*Figure 1. Compose services and networks. Only `web` publishes a port, on host loopback unless `AIUTO_BIND` selects another address. The `private` network is internal; `web` alone joins the `imports` network for public HTML import and OpenID Connect.*

## Curriculum and authority

The application associates academic years, topics, learning objectives and source snapshots with a course. Each active course has one lead professor and may have additional professors with teaching permissions. PostgreSQL associations use stable account IDs. Administrators select people using optional display names and unique usernames. Student access depends on enrolment, and auditors have read access to course oversight records. The API checks role and course membership for protected operations. Archiving withdraws routine course access while retaining the related assessment records.

## Question generation and publication

The generation worker handles one item at a time and persists progress after each item. It uses a PostgreSQL advisory lock shared with the examiner, yields between items, and checks for pending evaluations before claiming a job. Cancellation prevents a running job step from committing any late model result. A replacement worker resumes queued work under an exclusive worker lock. A running model request may complete before the next request can use the inference slot.

Teaching-file uploads are parsed before the course transaction begins, so a long PDF does not hold the course row lock. The write transaction then rechecks course access before saving the snapshot. The bank holds immutable question content and exact source text. Publication references an approved version ID. Exam selection snapshots publication IDs inside the selection transaction and retirement affects new selections. Student preview uses a whitelist of fields.

```mermaid
stateDiagram-v2
  direction LR
  [*] --> draft: generated, imported, or edited (new child version)
  draft --> approved: approve (rationale when flags need validation)
  draft --> rejected: reject
  approved --> published: publish (publications row)
  published --> retired: retire (retired_at set)
  retired --> [*]
  rejected --> [*]
```

*Figure 2. Question version lifecycle. Database triggers make reviewed versions immutable and allow a publication row to change only by retirement. An edit always creates a child draft. Sessions that already selected a retired version keep it.*

```mermaid
stateDiagram-v2
  direction LR
  [*] --> queued: POST /generation
  queued --> running: worker claims (no live evaluation pending)
  running --> queued: one item saved, more kinds remain
  running --> done: last item saved
  running --> failed: model or validation error after retry
  queued --> canceled: cancel
  running --> canceled: cancel (late result discarded)
  running --> queued: worker restart
```

*Figure 3. Generation job states. The worker and the examiner share one PostgreSQL advisory lock for inference, so a waiting oral evaluation runs before the next generation step.*

## Practice sessions

The oral examiner uses browser microphone capture and HTTP audio uploads, with local Silero VAD through Faster-Whisper. Kokoro returns synthesized WAV to the browser. If synthesis fails, the speech request returns HTTP 503 and the written question remains available for typed practice. Audio decoding flushes the resampler so the end of an answer reaches the recogniser. The browser controls playback and capture, while the server authorizes transitions and applies revision checks. The optional Three.js avatar follows playback amplitude and uses a CSS fallback when WebGL 2 is unavailable. Transcript text exists in process during evaluation and is persisted only when retention is configured and the student consents. For graded turns, the server validates every criterion and computes the total. If the model leaves coaching blank, the server uses the validated rubric to identify a criterion to review. A clarification request returns to the question without creating a score. Aggregate rubric scores and feedback are stored for formative use. Default retention is zero days for the transcript. The software does not persist raw audio.

```mermaid
stateDiagram-v2
  state "follow-up" as follow_up
  [*] --> ready: start session (versions pinned)
  ready --> listening: listen (voice)
  asking --> listening: listen (voice)
  follow_up --> listening: listen (voice)
  ready --> evaluating: typed answer
  asking --> evaluating: typed answer
  follow_up --> evaluating: typed answer
  listening --> evaluating: audio answer
  evaluating --> listening: no speech, or voice failure (503)
  evaluating --> asking: clarification, spoken "repeat", or text failure (503)
  evaluating --> follow_up: first attempt and follow-up requested
  evaluating --> next: graded (training)
  evaluating --> asking: graded, more questions (simulation)
  evaluating --> finished: graded, last question (simulation)
  next --> asking: next, more questions
  next --> finished: next, last question
  ready --> asking: repeat or clarify
  listening --> asking: repeat or clarify
  ready --> stopped: stop
  asking --> stopped: stop
  listening --> stopped: stop
  evaluating --> stopped: spoken "stop"
  next --> stopped: stop
  follow_up --> stopped: stop
  finished --> [*]
  stopped --> [*]
```

*Figure 4. Practice session states in `backend/exams.py`. Every transition increments `revision`, and clients send the revision they acted on, so late audio or answers for a superseded turn are rejected with 409. Maintenance stops sessions older than two hours.*

## Institutional sign-in and privacy

OpenID Connect and password sign-in both issue the existing first-party session. SSO uses authorization code flow with PKCE S256, a one-time state bound to an HttpOnly cookie, and an ID-token nonce. Microsoft uses a single Entra tenant and its user object ID. Google requires a verified ID-token hosted-domain claim and uses the OpenID Connect subject. The local account supplies all roles and enrollments. The web service exchanges the authorization code and retrieves signing keys over HTTPS. The application stores the linked identifier and discards provider tokens.

The private maintenance service applies retention independently of model inference. Student privacy export is scoped to the current account and preserves feedback visibility in simulations. Answer retention is opt-in. Withdrawal locks the account before changing its practice sessions and clearing answer text, while evaluation locks the exam before saving. Text and voice practice both use the same local formative evaluation, revision checks and question selection.


## Data model

```mermaid
erDiagram
  accounts ||--o{ login_sessions : "signs in"
  accounts ||--o{ sso_identities : "links"
  accounts ||--o{ courses : "leads (owner)"
  accounts ||--o{ course_professors : "teaches"
  courses ||--o{ course_professors : ""
  accounts ||--o{ enrollments : "enrolled"
  courses ||--o{ enrollments : ""
  courses ||--o{ years : ""
  years ||--o{ topics : ""
  topics ||--o{ objectives : ""
  courses ||--o{ sources : "snapshots"
  objectives ||--o{ objective_sources : ""
  sources ||--o{ objective_sources : ""
  courses ||--o{ questions : ""
  questions ||--o{ versions : "immutable versions"
  versions o|--o{ versions : "parent"
  objectives o|--o{ versions : "targets"
  versions ||--o| publications : "published as"
  courses ||--o{ imports : "Moodle XML"
  courses ||--o{ jobs : "generation"
  courses ||--o{ exams : "practice"
  accounts ||--o{ exams : "student"
  exams ||--o{ exam_questions : "pinned selection"
  publications ||--o{ exam_questions : ""
  exams ||--o{ turns : "scores, feedback, optional transcript"
  accounts ||--o{ audit : "actor"
  courses o|--o{ audit : ""
  courses ||--o| fixture_seeds : "synthetic seed"

  accounts {
    bigint id PK
    text username UK
    text display_name
    text password_hash "nullable for SSO-only"
    text role
    boolean disabled
  }
  courses {
    bigint id PK
    text title
    bigint owner FK
    boolean synthetic
    timestamptz archived_at
  }
  sources {
    bigint id PK
    text kind
    text sha256
    text body
    boolean scope_only
  }
  versions {
    bigint id PK
    bigint question_id FK
    bigint parent_id FK
    jsonb item
    jsonb flags
    text status "draft, approved, rejected"
  }
  publications {
    bigint version_id PK
    timestamptz published_at
    timestamptz retired_at
  }
  exams {
    bigint id PK
    text mode "training, simulation"
    text language "en, it"
    text input_mode "voice, text"
    text state
    integer revision
    boolean consent
  }
  turns {
    bigint exam_id PK
    integer position PK
    integer attempt PK
    jsonb scores
    text transcript
    timestamptz transcript_expires
  }
  jobs {
    bigint id PK
    text state
    integer priority
    jsonb payload
    jsonb result
  }
```

*Figure 5. PostgreSQL schema after migrations 001–005, simplified to the main columns. Course-scoped tables use composite `(course_id, id)` foreign keys so records cannot cross courses. A partial unique index (`exams_one_live`) admits one live practice session per deployment.*

## Integration boundaries

Moodle interchange uses protected, manually transferred Moodle XML files. Imported questions enter AIuto as drafts and exports contain active publications. The deployed architecture has no Moodle connector service or background synchronisation job. See [Moodle exchange](moodle_import_export_synchronization.md).

Sequence diagrams for answer evaluation and generation, and a fuller data model, are in [Diagrams and schemas](diagrams.md). See [Configuration](configuration.md) for deployment settings and [APIs](apis.md) for the application’s HTTP surface.
