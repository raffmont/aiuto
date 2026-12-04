# Diagrams and schemas

These diagrams describe the implementation in this repository: `compose.yaml`, `migrations/*.sql`, and the route modules in `backend/`. GitHub renders the Mermaid sources. Update a diagram in the same change as the behaviour it shows.

## Deployment topology

```mermaid
flowchart LR
    browser["Browser<br/>React UI, microphone, playback"]
    proxy["Optional HTTPS reverse proxy<br/>(institutional)"]
    subgraph host["Docker host (AIUTO_BIND:AIUTO_PORT, default 127.0.0.1)"]
        subgraph private["private network (internal: true)"]
            web["web<br/>FastAPI + built UI<br/>Pipecat WebRTC, Silero VAD<br/>Faster-Whisper STT, Kokoro TTS<br/>GPU"]
            worker["worker<br/>generation queue"]
            maintenance["maintenance<br/>retention sweep every 30 s"]
            migrate["migrate<br/>one-shot SQL migrations"]
            llm["llm<br/>llama.cpp, Qwen3-8B Q4_K_M<br/>GPU"]
            avatar["avatar<br/>SDXL base 1.0, YuNet<br/>avatar job queue, GPU"]
            voice["voice<br/>OpenVoice V2 tone colour converter<br/>HTTP on port 8090, GPU"]
            db[("db<br/>PostgreSQL 17<br/>volume: database")]
        end
        subgraph media["media network (internal: true, AIUTO_MEDIA_PREFIX.0/24)"]
            turn["turn<br/>coturn 4.10 TURN relay<br/>AIUTO_TURN_PORT TCP/UDP"]
        end
        models[/".models (read-only bind)"/]
        branding[/"branding (read-only bind)"/]
    end
    internet(("Public web<br/>HTML import, OIDC providers,<br/>SMTP server"))

    browser -- "same origin HTTP" --> proxy --> web
    browser -. "loopback, SSH tunnel or AIUTO_BIND address" .-> web
    browser -- "WebRTC audio and data channel<br/>(relay only, edge network)" --> turn
    turn -- "relays only to the media network" --> web
    web --> db
    worker --> db
    maintenance --> db
    migrate --> db
    avatar --> db
    web -- "OpenAI-compatible chat API" --> llm
    web -- "speaker embeddings, custom voice conversion" --> voice
    worker --> llm
    models --> web
    models --> llm
    models --> avatar
    models --> voice
    branding --> web
    web -- "imports network (egress)" --> internet
```

`web` publishes the application port and `turn` the relay port, both on loopback by default (`AIUTO_BIND`). The relay joins a separate `edge` network to publish its port and the internal `media` network, which it shares only with `web`; it refuses to relay to any other address. PostgreSQL and llama.cpp have no published ports. `web` is the only service on the egress network, which it uses for public HTML import, the OpenID Connect token and key endpoints and the SMTP server. The `avatar` service reads its jobs from PostgreSQL and writes the finished portrait back to it, so it needs no other connection. The `voice` service has no database access: `web` sends it audio and speaker embeddings and receives embeddings or converted audio.

## Data model

```mermaid
erDiagram
    accounts ||--o{ login_sessions : "signs in"
    accounts ||--o{ sso_identities : "linked to"
    accounts ||--o{ courses : "leads (owner)"
    courses ||--o{ course_professors : "teaching team"
    accounts ||--o{ course_professors : ""
    courses ||--o{ enrollments : ""
    accounts ||--o{ enrollments : "student"
    courses ||--o{ years : ""
    years ||--o{ topics : ""
    topics ||--o{ objectives : ""
    courses ||--o{ sources : "snapshots"
    objectives ||--o{ objective_sources : "mapped to"
    sources ||--o{ objective_sources : ""
    courses ||--o{ questions : ""
    questions ||--o{ versions : "immutable revisions"
    versions |o--o{ versions : "parent_id"
    objectives |o--o{ versions : "targets"
    versions ||--o| publications : "published as"
    courses ||--o{ imports : "Moodle XML"
    courses ||--o{ jobs : "generation queue"
    courses ||--o{ exams : ""
    accounts ||--o{ exams : "student"
    exams ||--o{ exam_questions : "pinned selection"
    publications ||--o{ exam_questions : ""
    exams ||--o{ turns : "scored attempts"
    accounts ||--o{ audit : "actor"
    courses |o--o{ audit : ""
    accounts ||--o{ account_tokens : "reset, invite"
    avatars |o--o{ courses : "presents"
    jobs |o--o| avatars : "generates"
    accounts |o--o{ avatars : "created_by"
    accounts |o--o{ voices : "created_by"
    accounts |o--o{ site_settings : "updated_by"
    courses |o--o{ metrics : ""

    accounts {
        bigint id PK
        text username UK
        text email UK "optional"
        text display_name
        text password_hash "nullable for SSO-only"
        text role
        bool disabled
    }
    courses {
        bigint id PK
        text title
        bigint owner FK
        bool synthetic
        timestamptz archived_at
        bigint avatar_id FK
        text voice_en
        text voice_it
    }
    sources {
        bigint id PK
        text title
        text provenance
        text kind
        text sha256
        text body
        bool scope_only
    }
    versions {
        bigint id PK
        bigint question_id FK
        bigint parent_id FK
        bigint objective_id FK
        jsonb item
        jsonb flags
        text status "draft|approved|rejected"
    }
    publications {
        bigint version_id PK
        timestamptz published_at
        timestamptz retired_at
    }
    exams {
        bigint id PK
        text mode "training|simulation"
        text language "en|it"
        text input_mode "voice|text"
        text state
        int position
        int revision
        text followup
        bool consent
    }
    turns {
        bigint exam_id PK
        int position PK
        int attempt PK
        jsonb scores
        text feedback
        text transcript "opt-in only"
        timestamptz transcript_expires
    }
    jobs {
        bigint id PK
        text kind "generate|avatar"
        bigint course_id FK "null for avatar"
        text state "queued|running|done|failed|canceled"
        jsonb payload
        jsonb result
        int priority
        bool notified
    }
    avatars {
        bigint id PK
        text name
        text style "stylized|cartoon|photorealistic"
        text origin "procedural|generated|uploaded"
        text prompt
        bigint seed
        jsonb config
        bytea image "WebP"
        bytea source "uploaded picture until ready"
        jsonb mouth
        jsonb consent "required for uploaded"
        text state "pending|ready|failed"
        bigint job_id FK
    }
    voices {
        bigint id PK
        text name
        real_array embedding "256 values"
        text base_en
        text base_it
        real tau
        real speech_seconds
        jsonb consent
        bigint created_by FK
    }
    voice_bases {
        text voice PK "Kokoro voice"
        real_array embedding "256 values"
    }
    account_tokens {
        text token_hash PK
        bigint account_id FK
        text purpose "reset|invite"
        timestamptz expires_at
        timestamptz used_at
    }
    site_settings {
        text key PK
        jsonb value
        bigint updated_by FK
    }
    outbox {
        bigint id PK
        text kind "reset|invite|notification|test"
        text recipient
        text body "cleared after sending"
        text state "queued|sent|failed"
        int attempts
    }
    metrics {
        bigint id PK
        text kind
        bigint course_id FK
        text language
        int ms
        bool ok
    }
```

`site_assets` holds an uploaded logo and `service_status` the heartbeats of `worker` and `avatar`. Neither is linked to other tables. A course's `voice_en` or `voice_it` holds a Kokoro voice name or `custom:<id>` for a row of `voices`; the reference is checked under a share lock when it is saved, and deleting a voice is refused while an active course uses it. `voice_bases` caches the embedding of each Kokoro base voice.

Database triggers from `migrations/002.sql` make a version immutable once reviewed and allow a publication only for an approved version. A publication can change only by setting `retired_at` once. The partial unique index `exams_one_live` admits one live exam across the deployment, because the examiner and the generator share one GPU inference slot.

## Question lifecycle

```mermaid
stateDiagram-v2
    [*] --> draft: generated by worker,<br/>imported from Moodle XML,<br/>or saved in the editor
    draft --> approved: approve (professor)<br/>rationale required when evidence,<br/>grounding, ambiguity, duplicate<br/>or true/false checks are unresolved
    draft --> rejected: reject (professor)
    approved --> published: publish (professor)
    published --> retired: retire (professor)
    retired --> [*]
    rejected --> [*]
    note right of published
        "Edit as new version" on any version
        creates a new child draft (parent_id)
    end note
```

Reviewed content is never modified in place. Editing creates a new draft whose `parent_id` points to the source version. Retirement removes a publication from new exam selections and written previews and keeps existing `exam_questions` rows intact.

## Practice session states

```mermaid
stateDiagram-v2
    [*] --> ready: POST /courses/{cid}/exams
    ready --> listening: listen (voice, after the question,<br/>on barge-in or Speak now)
    asking --> listening: listen (voice)
    follow_up --> listening: listen (voice)
    ready --> evaluating: text answer
    asking --> evaluating: text answer
    follow_up --> evaluating: text answer
    listening --> evaluating: recorded or streamed answer
    evaluating --> listening: no speech, or local failure (voice)
    evaluating --> asking: clarification, spoken "repeat",<br/>or local failure (text)
    evaluating --> follow_up: first attempt and model asks a follow-up
    evaluating --> next: scored (training)
    evaluating --> asking: scored (simulation, more questions)
    evaluating --> finished: scored (simulation, last question)
    next --> asking: next (more questions)
    next --> finished: next (last question)
    ready --> asking: repeat or clarify
    listening --> asking: repeat or clarify
    evaluating --> stopped: spoken "stop"
    ready --> stopped: stop, or maintenance after 2 h
    asking --> stopped: stop
    listening --> stopped: stop
    follow_up --> stopped: stop
    next --> stopped: stop
    finished --> [*]
    stopped --> [*]
```

`follow_up` is stored as `follow-up`. Every transition increments `revision`. Speech, answers and controls carry the revision they were issued for, and the server rejects or discards stale ones. Training returns feedback after each scored turn. Simulation releases feedback when the session is finished.

## Streamed spoken turn

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant T as turn (coturn)
    participant W as web (Pipecat pipeline)
    participant P as PostgreSQL
    participant S as Faster-Whisper
    participant L as llama.cpp
    participant K as Kokoro
    B->>W: GET /exams/{eid}/live (ICE settings, 4 h TURN credentials)
    B->>W: POST /exams/{eid}/live (SDP offer, microphone track, data channel)
    W-->>B: SDP answer, then Opus audio both ways through T
    B->>W: data channel: sync
    W->>P: check sign-in, course access, read session (revision r)
    W->>K: speak the question sentence by sentence
    W-->>B: audio, then after the last sentence set listening (r+1)
    Note over B,W: speaking now interrupts the examiner (barge-in)
    W->>W: Silero VAD: speech, then AIUTO_VAD_STOP_SECS of silence
    W->>S: transcribe the answer in memory (≤ 45 s)
    W->>P: process_answer(r+1, transcript): evaluating (r+2)
    W->>L: evaluate (same prompt and checks as recorded answers)
    W->>P: recheck revision, insert turn, transition
    W-->>B: data channel: session view
    W->>K: feedback or next question, first sentence first
    W-->>B: audio
```

Each step carries the generation it started in; an interruption, a command or a change made elsewhere (checked every two seconds) starts a new generation, and late results are dropped. If the student speaks again while the answer is being transcribed, the answer continues. When the call cannot be set up, the page falls back to the recorded-answer sequence below.

## Recorded answer evaluation sequence

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant W as web (FastAPI)
    participant P as PostgreSQL
    participant S as Faster-Whisper
    participant L as llama.cpp
    B->>W: POST /exams/{eid}/answer?revision=r (audio ≤ 3 MB)
    W->>P: lock exam, check state and revision, set evaluating (r+1)
    W->>S: decode ≤ 45 s, resample 16 kHz, VAD, transcribe
    W->>P: pg_advisory_xact_lock(inference slot)
    W->>L: evaluate prompt with JSON schema (rubric bounds)
    L-->>W: clarify / follow-up / feedback / scores
    W->>W: validate scores per criterion, compute total
    W->>P: lock exam, recheck revision, insert turn, transition
    W-->>B: session view (question, state, revision, feedback)
    B->>W: GET /exams/{eid}/speech/{revision}
    W-->>B: WAV from Kokoro, or 503 when synthesis is unavailable
```

The transcript is stored only when `AIUTO_TRANSCRIPT_DAYS` is positive and the student consented for that session. Audio is never stored.

## Generation sequence

```mermaid
sequenceDiagram
    autonumber
    participant UI as Professor UI
    participant W as web
    participant P as PostgreSQL
    participant Q as worker
    participant L as llama.cpp
    UI->>W: POST /courses/{cid}/generation (objective, kinds, language)
    W->>P: insert job (queued)
    loop one item per step
        Q->>P: try inference lock, skip while an exam is evaluating
        Q->>P: claim next queued job (running)
        Q->>P: read mapped, non-scope sources (first 1,600 chars, up to 4)
        Q->>L: generate (schema per question type)
        Q->>L: verify grounding, ambiguity, and true/false verdict
        Q->>P: if still running: insert draft version with flags, requeue or done
    end
    UI->>W: POST /courses/{cid}/jobs/{jid}/cancel
    W->>P: state = canceled (late results are discarded)
```

## Avatar lifecycle and generation

```mermaid
stateDiagram-v2
    [*] --> ready : stylized 3D character (procedural, drawn in the browser)
    [*] --> pending : POST /api/admin/avatars/generate (job queued)
    [*] --> pending : POST /api/admin/avatars/upload (picture stored, job queued)
    pending --> ready : portrait and detected mouth stored (uploaded picture deleted)
    pending --> failed : generation or picture error, or job canceled
    failed --> pending : POST /api/admin/avatars/{aid}/retry (new job)
    ready --> [*] : DELETE, only when no course uses it
    failed --> [*] : DELETE
```

```mermaid
sequenceDiagram
    autonumber
    participant UI as Administrator UI
    participant W as web
    participant P as PostgreSQL
    participant A as avatar service
    UI->>W: POST /admin/avatars/generate (name, style, description, seed)
    W->>P: insert avatar (pending) and job (kind avatar, queued)
    loop every 2 s
        A->>P: heartbeat with GPU memory and model state
        A->>P: claim job only if no live exam, queue not paused, 7,000 MiB GPU free
    end
    A->>A: load SDXL (fp16, CPU offload, VAE tiling) if not loaded
    A->>A: denoise, checking every 2 steps for cancel or a live exam
    alt an oral session went live
        A->>P: job back to queued
    else finished
        A->>A: YuNet locates face, eyes and mouth
        A->>P: store WebP and mouth, avatar ready, job done
    end
    A->>A: unload the model after 5 idle minutes
    UI->>W: PUT /admin/courses/{cid}/presentation (avatar, voices)
```

An uploaded picture used as it is needs no GPU: the service claims its job even while a session is live, crops the portrait around the largest face with YuNet and stores it. A redraw runs SDXL image-to-image on the cropped picture under the same conditions as a generation.

## Custom voices

```mermaid
sequenceDiagram
    autonumber
    participant UI as Administrator UI
    participant W as web
    participant V as voice service
    participant P as PostgreSQL
    UI->>W: POST /admin/voices/custom (samples, name, speaker, consent)
    W->>W: decode, resample to 22,050 Hz, keep voiced speech (at least 10 s)
    W->>V: POST /embed (voiced speech)
    V-->>W: speaker embedding (256 values)
    loop each candidate Kokoro base voice not yet measured
        W->>W: Kokoro speaks a calibration sentence
        W->>V: POST /embed
        W->>P: store in voice_bases
    end
    W->>P: insert voice (embedding, closest base per language, consent), samples discarded
    Note over UI,P: spoken practice in a course with a custom voice
    W->>W: Kokoro speaks the question in the base voice
    W->>V: POST /convert (audio, base and speaker embeddings, tau)
    alt converter available
        V-->>W: re-voiced audio
    else unavailable
        W->>P: metric voice_conversion failed, the base voice is played
    end
```

In the student's browser, the spoken question is fetched as WAV from Kokoro with the course voice, converted when the voice is custom. The page derives three mouth weights (open, wide, round) every 10 ms from the audio's energy, spectral balance and zero-crossing rate, and drives a WebGL mouth warp on the portrait or the 3D character's mouth while the audio plays.
