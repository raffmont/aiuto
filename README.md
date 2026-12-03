# AIuto

AIuto (Artificial Intelligence stUdent TutOring) is a self-hosted formative assessment prototype for English and Italian. Professors curate teaching sources and review generated questions. Enrolled students can preview written assessments or practice a spoken exam.

![Professor question bank with an open version, its rubric, cited evidence and verification flags](docs/images/06-professor-question-bank.png)

| Student practice | Written preview | Administration |
| --- | --- | --- |
| ![Typed practice session](docs/images/10-student-typed-practice.png) | ![Student written preview](docs/images/09-student-written-preview.png) | ![Account and course administration](docs/images/02-administration.png) |

The screenshots use the synthetic seed course. The [user interface tour](docs/user_interface.md) has the full set.

## Documentation

- [Getting started](docs/getting_started.md), [installation](docs/installation.md), and [configuration](docs/configuration.md)
- [User interface tour](docs/user_interface.md) with screenshots of every role
- [Architecture](docs/architecture.md), [diagrams and schemas](docs/diagrams.md), [development](docs/development.md), [artificial intelligence](docs/artificial_intelligence.md), and [APIs](docs/apis.md)
- [Moodle configuration](docs/moodle_configuration.md) and [Moodle import, export, and synchronization](docs/moodle_import_export_synchronization.md)
- [Test report](docs/TEST_REPORT.md) and [known limitations](docs/KNOWN_LIMITATIONS.md)

## How it fits together

```mermaid
flowchart LR
    browser["Browser"] -->|"same origin, loopback port"| web["web: FastAPI + React UI<br/>Faster-Whisper, Kokoro"]
    web --> db[("PostgreSQL")]
    web --> llm["llama.cpp<br/>Qwen3-8B"]
    worker["worker: question generation"] --> db
    worker --> llm
    maintenance["maintenance: retention"] --> db
```

All inference runs locally on the GPU host. Only `web` publishes a port, on loopback unless `AIUTO_BIND` says otherwise. See [diagrams and schemas](docs/diagrams.md) for the network topology, data model, question lifecycle and practice-session state machine.

## Start with Docker Compose

Install Docker Engine with Compose, a CUDA-capable NVIDIA driver and NVIDIA Container Toolkit, Python 3, and curl. Allow about 7 GB of disk space for model weights plus container images. Bootstrap requires package registries and model setup requires the published artifact hosts. The running model engines use local files.

~~~sh
./aiuto doctor
./aiuto bootstrap
./aiuto models
./aiuto start
./aiuto seed
./aiuto status
./aiuto test
~~~

Open [http://localhost:8780](http://localhost:8780). Bootstrap generates the fixture passwords once and writes them to the private .env file. Seed preserves existing passwords.

| Username | Password key |
| --- | --- |
| admin | AIUTO_ADMIN_PASSWORD |
| professor | AIUTO_PROFESSOR_PASSWORD |
| student | AIUTO_STUDENT_PASSWORD |
| auditor | AIUTO_AUDITOR_PASSWORD |

To run on a different port, set both AIUTO_PORT and AIUTO_ORIGIN before start. AIUTO_BIND (default 127.0.0.1) selects the host address; see [Configuration](docs/configuration.md).

### Target host

On the reference host the service is published at http://193.205.230.76:8270 (`AIUTO_BIND=0.0.0.0`, `AIUTO_PORT=8270`, `AIUTO_ORIGIN=http://193.205.230.76:8270,http://localhost:8270`). Over the plain-HTTP public origin, browsers block the microphone, so voice practice is unavailable there and passwords are not encrypted in transit. For voice practice, open http://localhost:8270 through a tunnel, which the second listed origin accepts:

~~~sh
ssh -N -L 8270:127.0.0.1:8270 user@deployment-host
~~~

`AIUTO_ORIGIN` accepts a comma-separated list. The first origin decides the cookie Secure attribute and the SSO redirect URI.

For a separately authorized HTTPS reverse proxy, set AIUTO_ORIGIN to the exact HTTPS origin, retain the loopback binding, and point the proxy at that published port. Session cookies use the Secure attribute with an HTTPS origin.

## Account and course administration

Administrators can browse and search professor and course lists, create and edit accounts, reset passwords, change roles, and deactivate or reactivate users. Professor accounts can have a display name alongside their unique username. Deactivation revokes sign-in sessions and removes additional teaching assignments. Assign a new lead professor before deactivating a lead or changing their role.

Administrators can create, edit, and archive courses. Each active course has a lead professor and can have additional professors with the same teaching permissions. Search the assignment controls by display name or username. Archiving hides the course from routine access and preserves its sources, question versions, publications, audit records, and practice history.

Teaching-material uploads accept PDF, plain text, Markdown, HTML, and Moodle XML files up to 50 MiB. PDFs need readable text and may contain up to 600 pages and 1,500,000 extracted characters. The extracted-text limit for HTML, plain text, and Markdown is 600,000 characters. Public HTML fetched by URL has an 8 MiB limit. If using a reverse proxy, allow a request body of at least 51 MiB for the teaching-material upload route to accommodate multipart overhead.

## Institutional sign-in

Configure a Microsoft Entra single-tenant **Web** app, a Google Workspace OAuth **Web application**, or both. Register the exact redirect URI for each enabled provider, using the public HTTPS origin configured in `AIUTO_ORIGIN`.

| Provider | Redirect path | Environment keys |
| --- | --- | --- |
| Microsoft Entra ID | `/api/sso/microsoft/callback` | `AIUTO_MICROSOFT_CLIENT_ID`, `AIUTO_MICROSOFT_CLIENT_SECRET`, `AIUTO_MICROSOFT_TENANT_ID` |
| Google Workspace | `/api/sso/google/callback` | `AIUTO_GOOGLE_CLIENT_ID`, `AIUTO_GOOGLE_CLIENT_SECRET`, `AIUTO_GOOGLE_HOSTED_DOMAIN` |

For Google, use an Internal audience when the Cloud project belongs to the Workspace organization. Use an approved institutional domain. Microsoft identity is bound to the Entra user object ID (`oid`) in the configured tenant. Google identity is bound to the verified OpenID Connect `sub` from the institution’s enrollment workflow. Obtain Google subjects through an institution-controlled identity workflow that validates the provider token and verifies the person before linking. Treat the subject as an opaque identifier. An administrator can create a local account with an empty password, then a Docker operator can link it. For a fresh SSO-only deployment, start Compose with the academic provider configured and provision the first administrator from the deployment host. Use the same command with the applicable role for other accounts.

~~~sh
./aiuto identity create username administrator
./aiuto identity link username microsoft ENTRA_USER_OBJECT_ID
./aiuto identity link username google GOOGLE_OIDC_SUBJECT
./aiuto identity unlink username microsoft
./aiuto identity disable username
./aiuto identity enable username
~~~

Course enrollment and role assignment stay in AIuto. After verifying an institutional administrator can sign in, you can set `AIUTO_PASSWORD_LOGIN=false` and recreate the web container. Disable or unlink accounts during offboarding to revoke their AIuto sessions. Signing out ends the AIuto session. Provider sessions follow institutional policy. Configure the reverse proxy to suppress callback query strings in access logs. [Microsoft OpenID Connect](https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc) · [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)

## Branding and accessibility

The default Parthenope-inspired theme uses a navy masthead, serif display typography, and AIuto’s own mark. Set `AIUTO_THEME` to `parthenope`, `classic`, or `high-contrast`. Set `AIUTO_BRAND_NAME` and `AIUTO_TAGLINE` in the deployment’s `.env`. An empty tagline hides that line. To use an approved institutional logo, place a PNG, WebP or JPEG of up to 1 MiB at `branding/logo.png`, `branding/logo.webp` or `branding/logo.jpg`. The app serves the image locally. Apply environment changes with `docker compose up -d web`. [Parthenope visual identity](https://www.uniparthenope.it/Portale-Ateneo/Identita_visiva)

Typed practice uses the same published prompts and local feedback as oral practice and works with a keyboard without microphone permission. If local speech synthesis is unavailable, the question audio request returns HTTP 503 and the written question remains on screen, so students can continue with typed answers. The interface includes visible focus, a skip link, reduced-motion support and text equivalents for spoken prompts and feedback. WCAG 2.2 AA is the verification target. Before publishing an accessibility statement, review complete user journeys with a screen reader, keyboard, 400% zoom and Windows forced colors, and review the accessibility of imported teaching material. Set `AIUTO_ACCESSIBILITY_STATEMENT_URL` to link the institution’s published statement. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)

## Privacy and retention

Configure `AIUTO_PRIVACY_CONTROLLER` and `AIUTO_PRIVACY_CONTACT` with the institution’s controller name and privacy email address. Set `AIUTO_PRIVACY_NOTICE_URL` to link the institution’s full notice from the sign-in page and workspace. Signed-in users can download account and activity data. Students can withdraw transcript retention for existing sessions and delete their retained answers there.

`AIUTO_TRANSCRIPT_DAYS` defaults to zero. Set it to 1–30 to offer separate, per-session consent to retain typed or transcribed answer text. Audio is processed locally and discarded. Feedback and scoring are separate practice records and may contain information from a response. The maintenance service expires transcripts, practice records (default `AIUTO_PRACTICE_DAYS=180`), audit records (default `AIUTO_AUDIT_DAYS=365`), and stale authentication state. Returning transcript retention to zero clears stored transcripts. Existing expiry dates remain in effect when changing between positive transcript settings. Apply retention changes with `docker compose up -d web maintenance`. Course accounts, enrollments, teaching content, proxy logs, and backups require institutional lifecycle policies.

Before using real student data, the institution must review processing purposes and lawful bases, approve retention and backup schedules, assess provider arrangements and transfers, and complete its Article 13 notice and applicable impact assessment. Provide a verified route for handling rights requests, including changes to account or course records and review of any applicable erasure exceptions. Apply the same retention and rights procedures to restored backups. Establish a route to challenge feedback and seek human review. [GDPR, Articles 5, 12–22, 25, 28, 32 and 35](https://eur-lex.europa.eu/eli/reg/2016/679)

## Operations

~~~sh
./aiuto status
docker compose logs --tail=100 web worker llm db
./aiuto migrate
./aiuto benchmark --turns 1
./aiuto stop
~~~

Acceptance checks that create records run on a separate Compose project that `scripts/isolated` prepares. Use it for the browser walkthrough, the physical-microphone session, `./aiuto generation`, `./aiuto load` and `scripts/test-moodle`. See [Development and verification](docs/development.md#acceptance-harnesses).

Stop preserves state. Deploy from a git clone of this repository that tracks `main`. `.env`, `.models`, `.runtime`, `.docker-data` and the logo files in `branding/` are ignored, so `git pull` leaves them untouched, and the database lives in the Compose volume. To deploy an update, take a database backup as below, tag the running image for rollback with `docker tag aiuto-app:local aiuto-app:rollback-$(date +%Y%m%d-%H%M)`, run `git pull --ff-only`, then rebuild and restart. Start runs the migration service before the application services, and the web health check gates readiness.

~~~sh
./aiuto bootstrap
./aiuto start
./aiuto status
./aiuto test
~~~

Bootstrap leaves an existing `.env` untouched. To roll back, tag the previous `aiuto-app:local` image before rebuilding and restore the pre-update dump if a migration has run. Back up the database into a private directory on authorized storage.

~~~sh
umask 077
docker compose exec -T db pg_dump -U aiuto -Fc aiuto > /path/to/private/aiuto.dump
~~~

Back up .env independently with restricted access. Validate restores against a separate database with pg_restore --exit-on-error. Keep the old database available until the restore is verified. Protect and retire database backups according to the same retention policy.

See [demo](docs/DEMO.md), [architecture](docs/architecture.md), [licenses](docs/LICENSES.md), [test report](docs/TEST_REPORT.md), and [limitations](docs/KNOWN_LIMITATIONS.md).
