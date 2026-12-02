# Development and verification

AIuto’s implementation is organised around a FastAPI application, a React and TypeScript interface, and a PostgreSQL schema managed by ordered SQL migrations. Browser-facing contracts are defined in the Python route modules and consumed by the typed client in `frontend/src/api.ts`. Preserve the explicit student projection whenever course or assessment data changes.

| Location | Responsibility |
| --- | --- |
| `backend/` | Authentication, authorisation, curriculum, question bank, practice, inference and maintenance |
| `frontend/src/` | Administrator, professor and student workflows |
| `migrations/` | Ordered PostgreSQL schema revisions |
| `prompts/` | Generation, verification and evaluation instructions |
| `fixtures/`, `tests/` | Labelled synthetic inputs and verification cases |
| `scripts/` | Explicit asset provisioning, Moodle native-import verification, and documentation screenshots |
| `docs/diagrams.md`, `docs/images/` | Mermaid diagrams and UI screenshots that must track the implementation |

## Build and validate

Use a distinct Compose project, database volume and loopback port for checks that create or modify records. Keep the deployment environment and model assets out of the repository. The frontend’s independent type and bundle check uses Node and its lockfile:

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

The application image builds the frontend and bundles it with the API. After rebuilding and starting an isolated stack, run `./aiuto test`. Seed synthetic data where database tests require published questions. Test migrations both with an empty database and with records from the preceding schema when a revision affects existing accounts, course membership or assessment history.

For a CPU-only check on a workstation, start only the database, migration, web and maintenance services under a separate project name, with a private env file and a Compose override that removes the GPU reservation and model bind mount from `web`:

```sh
docker compose -p aiuto-check --env-file /private/path/check.env -f compose.yaml -f /private/path/override.yaml up -d --wait db migrate web maintenance
docker compose -p aiuto-check --env-file /private/path/check.env -f compose.yaml -f /private/path/override.yaml run --rm migrate python -m backend.seed
docker compose -p aiuto-check --env-file /private/path/check.env -f compose.yaml -f /private/path/override.yaml exec -T web python -m unittest discover -s tests -v
docker compose -p aiuto-check down -v
```

Model-dependent routes then return 503, which exercises the failure paths. Screenshots in `docs/images/` are captured from the synthetic seed in such a stack at 1280 px width with `AIUTO_BROWSER_URL=http://localhost:PORT python3 scripts/screenshots.py docs/images < /private/path/check.env` (Playwright; set `AIUTO_BROWSER_EXECUTABLE` to use an installed Chrome). Recapture them when a visible workflow changes, and keep the Mermaid figures in [architecture](architecture.md) aligned with the migrations, the session state machine in `backend/exams.py` and the job states in `backend/worker.py`.

### Isolated CPU verification stack

On a workstation without an NVIDIA GPU, verify the API, database and UI with a separate Compose project. Use a private env file with its own port and origin, such as `AIUTO_PORT=18790` and `AIUTO_ORIGIN=http://localhost:18790`, plus `AIUTO_STT_DEVICE=cpu`. Add an override that gives the app services a separate image tag and removes the web GPU request and model bind mount:

```yaml
services:
  web: { image: aiuto-app:review, gpus: !reset [], volumes: !reset [] }
  migrate: { image: aiuto-app:review }
  maintenance: { image: aiuto-app:review }
  worker: { image: aiuto-app:review }
```

```sh
C="docker compose -p aiuto-review --env-file /private/review.env -f compose.yaml -f /private/override.yaml"
$C build web
$C up -d --wait db migrate web maintenance
$C run --rm migrate python -m backend.seed
$C exec -T web python -m unittest discover -s tests -v
```

Check `docker compose ... config` before starting it, and remove the project with `$C down -v` afterwards. Model-dependent requests return 503 in this stack. Diagrams in `docs/diagrams.md` should parse with Mermaid 11. Regenerate the screenshots with `scripts/screenshots.py` (see [user interface tour](user_interface.md)) when a page changes.

Check role restrictions, cross-course access and state transitions alongside the visible workflow. Evidence from a synthetic browser, local inference run, Moodle import or human rating should identify its environment and inputs. Record observations and unexecuted requirements in [TEST_REPORT.md](TEST_REPORT.md). Update the relevant guide and API description in the same change as the implementation. The [contributor instructions](../AGENTS.md) define the repository conventions.
