# Development and verification

AIuto’s implementation is organised around a FastAPI application, a React and TypeScript interface, and a PostgreSQL schema managed by ordered SQL migrations. Browser-facing contracts are defined in the Python route modules and consumed by the typed client in `frontend/src/api.ts`. Preserve the explicit student projection whenever course or assessment data changes.

| Location | Responsibility |
| --- | --- |
| `backend/` | Authentication, authorisation, curriculum, question bank, practice, inference and maintenance |
| `frontend/src/` | Administrator, professor and student workflows |
| `migrations/` | Ordered PostgreSQL schema revisions |
| `prompts/` | Generation, verification and evaluation instructions |
| `fixtures/`, `tests/` | Labelled synthetic inputs and verification cases |
| `scripts/` | Explicit asset provisioning, isolated verification stacks, acceptance harnesses (browser walkthrough, microphone session, Moodle native import) and documentation screenshots |
| `docs/diagrams.md`, `docs/images/` | Mermaid diagrams and UI screenshots that must track the implementation |

## Build and validate

Use a distinct Compose project, database volume and loopback port for checks that create or modify records. Keep the deployment environment and model assets out of the repository. The frontend’s independent type and bundle check uses Node and its lockfile:

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

The application image builds the frontend and bundles it with the API. After rebuilding and starting an isolated stack, run `./aiuto test`. Seed synthetic data where database tests require published questions. Test migrations both with an empty database and with records from the preceding schema when a revision affects existing accounts, course membership or assessment history.

### Isolated verification stack

`scripts/isolated NAME PORT [--cpu]` prepares a separate Compose project for checks that create or modify records. It writes a private env file with fresh passwords and a Compose override to `.runtime/isolated/NAME/` (git-ignored). It prints the `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE` and `COMPOSE_ENV_FILES` variables that select the project, together with `AIUTO_ENV_FILE` and `AIUTO_BROWSER_URL`. The project gets the image tag `aiuto-app:NAME`, its own database volume and networks, the loopback port, the relay port PORT+10000 and its own media subnet (`172.31.(PORT mod 250).0/24`). The helper refuses the name `aiuto` and the live port. After `eval`, every `docker compose`, `./aiuto` and `scripts/test-moodle` command in that shell targets the isolated project:

```sh
eval "$(scripts/isolated review 18790 --cpu)"
docker compose config --quiet
docker compose build web
docker compose up -d --wait db migrate web maintenance turn   # with models on the GPU host: ./aiuto start
./aiuto seed
./aiuto test
docker compose down -v                                    # when finished
```

The project also tags its avatar image `aiuto-avatar:NAME`. Build it with `docker compose build avatar` (PyTorch with CUDA 13 wheels, several GB) and start it with the other services when the check covers avatar generation. On a CPU-only stack, leave `avatar` and `voice` out of `docker compose up`: they request a GPU. The `voice` service runs from the same image; its own tests need PyTorch and the converter files and run in that container: `docker compose run --rm --no-deps -v ./tests:/app/tests:ro voice python -m unittest tests.test_voice_service -v`.

`--cpu` removes the web GPU request and the model bind mount, and sets `AIUTO_STT_DEVICE=cpu`. Model-dependent requests then return 503, which exercises the failure paths. Without `--cpu`, the project also runs its own `llm` and `worker`. On the reference host, the helper warns when less than about 9,000 MiB of GPU memory is free. In that case, schedule the run when the live stack can spare the GPU.

Diagrams in `docs/diagrams.md` should parse with Mermaid 11. Screenshots in `docs/images/` are captured from the synthetic seed at 1280 px width with `python3 scripts/screenshots.py docs/images < "$AIUTO_ENV_FILE"` (Playwright; set `AIUTO_BROWSER_EXECUTABLE` to use an installed Chrome). Recapture them when a visible workflow changes. Keep the Mermaid figures aligned with the migrations, the session state machine in `backend/exams.py`, the job states in `backend/worker.py` and the avatar states in `backend/avatars.py` and `backend/avatar_service.py`. The spoken-avatar screenshot needs speech synthesis; the script skips it on a stack without models.

## Acceptance harnesses

Each harness writes JSON Lines labelled with its data source and never prints passwords, audio or transcripts. Run them against an isolated project. Copy the results you cite to `docs/evidence/`.

| Command | Covers | Needs |
| --- | --- | --- |
| `python3 scripts/walkthrough.py --out F --shots DIR < "$AIUTO_ENV_FILE"` | Professor and student UI. Keyboard sign-in and tab navigation, focus visibility, failed sign-in and approval messages, draft, approval, publication, revision, rejection and retirement, queuing and canceling generation, the auditor’s read-only view, formative labels, written preview, typed practice, privacy export, and 320 px reflow (FR-09, FR-10, FR-20, NF-09, NF-11). | Playwright on the operator’s machine. Add `--generation` to wait for a real job. |
| `python3 scripts/mic_session.py --language en --participant P1 --out F < "$AIUTO_ENV_FILE"` | Guided spoken session with a physical microphone and speaker. It records the state sequence, the time from answer upload to audible playback, the delay from interruption to pause, and the operator’s answers about audibility and recognition (FR-14, FR-15, client part of NF-04). | A consenting participant per language, a visible browser and a model-enabled stack. `--synthetic` rehearses with a fake microphone and is not FR-14 evidence. |
| `python3 tests/browser_live.py --language en --answer A.wav --command R.wav [--turns 30] --out F < "$AIUTO_ENV_FILE"` | Streaming examiner in Chrome through the relay. It replaces the microphone with a Web Audio stream (synthetic noise floor) and plays the given synthetic answer and "repeat" command on cue. It records, per turn, the time from the end of the answer to audible examiner audio and the server's own measurement, then checks a spoken "repeat", barge-in (time to silence), the silence notice, reconnecting after a reload and stop, and summarises median, p95 and maximum (FR-15, NF-04). One warm-up turn is excluded. | A model-enabled stack with `llm`, the web and relay ports reachable (tunnel both), Playwright. |
| `python3 tests/browser_lipsync.py [en\|it] < "$AIUTO_ENV_FILE"` | Course avatar and lip sync in Chrome during a spoken question, with a fake microphone. It samples the avatar's mouth region on every animation frame while the question is spoken and afterwards, and reports how often it moves in each phase, the frame rate, the speech request status and whether generated portraits carry the AI label. It stops its session even on failure. | Playwright, `speech synthesis` models, a course avatar chosen by an administrator. |
| `python3 tests/presentation_check.py http://localhost:PORT SAMPLE.wav … < "$AIUTO_ENV_FILE"` | Avatars from uploaded pictures and custom voices. It generates a portrait of an imaginary person, uploads it off-centre and sideways with an EXIF orientation, as it is and redrawn as a cartoon, checks the refusals without consent and of other formats, creates a custom voice from the given samples, times previews with and without conversion and assigns both to a course. Make synthetic samples with `docker compose exec -T web python -c 'import sys; from backend.voice import synthesize; sys.stdout.buffer.write(synthesize(TEXT, "en", "am_onyx"))' > sample.wav`. | Pillow on the machine that runs it, `avatar` and `voice` with their models. |
| `./aiuto generation run` / `./aiuto generation run --cancel-running` / `./aiuto generation sheet < F` | Grounded drafts for all five types in both languages. It records timing, model flags and structural problems for each item, checks cancellation during inference, and produces a CSV sheet for independent professor review (FR-06–FR-08, FR-20). | `llm` and `worker`. |
| `./aiuto load --students 4 --seconds 60 [--turns 10 --voice]` | Read latency percentiles at the given concurrency, simultaneous session admission against the two- and four-session target, and typed or synthetic-speech turn latency in both languages (NF-04 server part, NF-05). It creates `load-*` students and deactivates them afterwards. | Models for `--turns`. Sample GPU memory with `nvidia-smi … -l 1`. |
| `scripts/test-moodle [--xml FILE \| --course TITLE]` | Moodle 4.5.4 native import of an exported artifact. Expected types come from the artifact itself. Moodle’s own XML writer re-exports the imported questions for comparison of name, type, text and answer fractions (FR-11). | Docker and network access to download Moodle once (`.runtime/moodle/`). Set `MOODLE_SHA256` to pin the archive. |

### Maintenance-window run on the GPU host

The live stack and a second model stack do not fit in GPU memory together. `scripts/host-acceptance [--live DIR] [--port PORT] [--dry-run]` runs the model-dependent harnesses in one window. Run it from a separate test checkout on the host, with `.models` linked to the live checkout's models. It reports live sessions and pending jobs, and on confirmation it stops only the live `web`, `worker` and `llm` containers; the live database keeps running. It then builds, seeds and tests the isolated project `aiuto-accept`, samples `nvidia-smi` and runs generation, cancellation, the review sheet, load with spoken turns and the Moodle import. Each step asks for confirmation. It then prints the tunnel, walkthrough and microphone commands for the workstation and waits. On exit, including after a failure or Ctrl-C, it removes the isolated project, restarts the live stack with `./aiuto start` and runs `./aiuto test` there. Results go to `.runtime/acceptance/<timestamp>/` in the test checkout. Set `AIUTO_SSH_HOST` to the host name your workstation uses in the printed commands.

```sh
git clone -b BRANCH REPOSITORY ~/aiuto-accept && cd ~/aiuto-accept && ln -s ~/aiuto/.models .models
AIUTO_SSH_HOST=rainbow scripts/host-acceptance --dry-run
AIUTO_SSH_HOST=rainbow scripts/host-acceptance
```

The existing `./aiuto benchmark` (server latency), `python -m backend.soak` (20-minute session) and `python -m backend.smoke` checks remain available inside the web container.

Check role restrictions, cross-course access and state transitions alongside the visible workflow. Evidence from a synthetic browser, local inference run, Moodle import or human rating should identify its environment and inputs. Record observations and unexecuted requirements in [TEST_REPORT.md](TEST_REPORT.md). Update the relevant guide and API description in the same change as the implementation. The [contributor instructions](../AGENTS.md) define the repository conventions.
