# Architecture and trust boundaries

The [diagrams and schemas](diagrams.md) page shows the Compose topology, the data model, the question lifecycle, the practice-session state machine, and the evaluation and generation sequences.

FastAPI serves the React/TypeScript build and API at one browser origin. PostgreSQL persists account sessions, enrollment, source versions, objective mappings, question versions, publications, audit events, jobs, exam state, site settings, the email outbox, avatars and operation timings. A Compose migration service applies the SQL files in a transaction. The database, llama.cpp and the avatar generator run on an internal network and have no published ports. The application additionally has an egress network for public HTML import, OpenID Connect and SMTP.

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
      avatar["avatar<br/>SDXL base 1.0, YuNet (GPU)"]
      voice["voice<br/>OpenVoice V2 converter (GPU)"]
      db[("db<br/>PostgreSQL 17<br/>named volume")]
    end
    models[/".models (read-only)"/]
  end
  internet(("Public HTML<br/>source import"))
  idp(("Entra ID /<br/>Google Workspace"))
  smtp(("SMTP server"))
  browser -- "HTTPS proxy or SSH tunnel" --> web
  web --> db
  worker --> db
  maintenance --> db
  migrate --> db
  avatar -- "avatar jobs, portraits, heartbeat" --> db
  web -- "evaluate" --> llm
  web -- "custom voices" --> voice
  worker -- "generate, verify" --> llm
  models -.-> llm
  models -.-> web
  models -.-> avatar
  models -.-> voice
  web -- "imports network: URL import (public IPs only)" --> internet
  web -- "imports network: OIDC code exchange" --> idp
  web -- "imports network: outbox delivery" --> smtp
```

*Figure 1. Compose services and networks. Only `web` publishes a port, on host loopback unless `AIUTO_BIND` selects another address. The `private` network is internal; `web` alone joins the `imports` network for public HTML import, OpenID Connect and email.*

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

## Administration console

Administrators work in a separate console with a dashboard and six sections: Settings, Accounts, Courses, Moodle integration, Computation and Analytics. The console uses the same API, session and CSRF checks as the rest of the application, and every route under `/api/admin` requires the administrator role. Each change is written to the audit log.

Settings saved in the console are stored in `site_settings` and layered over the `.env` defaults, so a fresh deployment behaves as configured in `.env` until an administrator changes a section. The SMTP password is encrypted with Fernet under a key derived (HKDF-SHA256) from the database password and is never returned by the API. The console refuses to turn off password sign-in until an enabled provider is linked to an active administrator.

Deletion is permanent only for records without history. An account with audit entries, jobs, practice sessions or led courses, or a course with sources, questions, jobs, sessions or enrolments, must be deactivated or archived instead. Deleting an unused course keeps its audit entries with the course reference cleared. Archived courses can be restored.

Email leaves through an outbox. Request handlers insert a message, and a sender thread in `web` delivers it, retrying up to five times, and clears the body once sent. Reset and invitation links carry a random token in the URL fragment, are stored as SHA-256 hashes, expire after one hour or seven days, and work once. Setting a password through a link ends that account's other sessions.

The worker and the avatar service record heartbeats in `service_status`. The web service, the worker and the evaluator record operation timings in `metrics` (speech synthesis, transcription, answer evaluation, generation steps), which the dashboard and analytics read. The web container queries `nvidia-smi` for GPU telemetry. Maintenance removes metrics, expired tokens and old outbox rows on the retention schedule.

## Avatars and lip sync

Each course can present a different examiner avatar and voices. Stylized 3D characters are procedural: the browser draws them with three.js from a palette and head shape. Generated avatars are portraits made by the `avatar` service with SDXL base 1.0 and the madebyollin fp16 VAE, from fixed style templates (photorealistic, cartoon, stylized 3D) and a short description of an imaginary character. The description is reduced to letters, digits and basic punctuation, so it cannot add prompt weights or sections, and a fixed negative prompt asks for a closed, neutral mouth. The YuNet face detector then locates the face, eyes and mouth. Administrators can correct the mouth position and size. Uploaded pictures follow the same path: the service decodes them with Pillow under a 40-megapixel limit, applies the EXIF orientation, crops a square portrait around the largest detected face on the CPU and, if asked, redraws it with SDXL image-to-image sharing the loaded pipeline. A consent record is required and stored with the avatar, and the uploaded picture is deleted once the avatar is ready.

The avatar service is a separate container with its own pinned Python environment (PyTorch, diffusers). It shares the GPU with the language model and the speech models, so a job starts only when no oral session is live, the queue is not paused and at least 7,000 MiB of GPU memory are free. It checks every two denoising steps and requeues the job if a session goes live or the job is canceled. It runs the model with CPU offload and VAE tiling and unloads it after five idle minutes. Cropping an uploaded picture needs no GPU and is claimed at any time, also during a live session.

Custom voices use the OpenVoice V2 tone colour converter in the `voice` service, a small HTTP service on the private network that runs from the avatar image and keeps the 131 MB converter loaded on the GPU. Its network code is copied from OpenVoice (MIT) into `backend/openvoice/`, with relative imports as the only change; the watermarking and text front end of OpenVoice are not used. When a custom voice is created, the web service decodes and trims the samples and the converter's reference encoder averages a 256-value speaker embedding over 10-second pieces; only the embedding is stored. The Kokoro base voices are measured once from a calibration sentence (`voice_bases`), and the closest one per language becomes the custom voice's base. For each spoken question, Kokoro speaks in the base voice, the web service resamples it to 22,050 Hz and the converter maps it from the base voice's embedding to the speaker's. If the converter fails, the base voice is played and the failure is recorded.

Lip sync runs in the browser and needs no extra model. The spoken question arrives as a WAV from Kokoro in the course voice. The page decodes it and computes three mouth weights every 10 ms: openness from the signal energy, width from high-band energy and zero-crossing rate, and roundness from low-band energy. The weights are smoothed and applied 30 ms ahead of the audio clock. On a portrait, a WebGL fragment shader warps the mouth region (jaw drop, upper-lip lift, mouth interior and teeth, width) and adds blinking. On a 3D character, the mouth mesh is scaled. Without WebGL 2, a simple animated face is shown. Students see an "AI-generated avatar" label next to generated or redrawn portraits, "Photo animated by AI" next to uploaded pictures and a note when the voice is a custom voice. The portrait image is served only to members of a course that uses it.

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
  avatars |o--o{ courses : "presents"
  jobs |o--o| avatars : "generates"
  accounts |o--o{ voices : "created_by"
  accounts ||--o{ account_tokens : "reset, invite"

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
    bigint avatar_id FK
    text voice_en
    text voice_it
  }
  avatars {
    bigint id PK
    text style
    text origin "procedural, generated, uploaded"
    bytea image
    jsonb mouth
    jsonb consent
    text state "pending, ready, failed"
  }
  voices {
    bigint id PK
    text name
    real_array embedding
    text base_en
    text base_it
    jsonb consent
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

*Figure 5. PostgreSQL schema after migrations 001–006, simplified to the main columns. Settings, the email outbox, service heartbeats and metrics are in the fuller model in [diagrams and schemas](diagrams.md). Course-scoped tables use composite `(course_id, id)` foreign keys so records cannot cross courses. A partial unique index (`exams_one_live`) admits one live practice session per deployment.*

## Integration boundaries

Moodle interchange uses protected, manually transferred Moodle XML files. Imported questions enter AIuto as drafts and exports contain active publications. The deployed architecture has no Moodle connector service or background synchronisation job. See [Moodle exchange](moodle_import_export_synchronization.md).

Sequence diagrams for answer evaluation and generation, and a fuller data model, are in [Diagrams and schemas](diagrams.md). See [Configuration](configuration.md) for deployment settings and [APIs](apis.md) for the application’s HTTP surface.
