# Configuration and institutional governance

AIuto reads deployment settings through Docker Compose. Use `.env.example` as the inventory for a private `.env`. Recreate the affected services after changing their environment. The expected browser origin, local roles and institutional retention policy determine how the application is used.

| Setting | Meaning |
| --- | --- |
| `AIUTO_PORT`, `AIUTO_ORIGIN` | Published port and exact browser origin, defaulting to `8780` and `http://localhost:8780`. `AIUTO_ORIGIN` can list several origins separated by commas, for example a public address and `http://localhost:PORT` for an SSH tunnel. Sign-in and changes are accepted from any listed origin. The first one decides whether session cookies are Secure and is the base of the SSO redirect URI |
| `AIUTO_BIND` | Host address the web port is published on. The default, `127.0.0.1`, allows loopback access only. `0.0.0.0` publishes on every interface, and Docker’s published ports bypass host firewalls such as ufw. With a non-loopback plain-HTTP origin, browsers block the microphone, passwords travel unencrypted and SSO is refused, so prefer an HTTPS reverse proxy |
| `AIUTO_DB_PASSWORD` | PostgreSQL password shared with the services that connect to the database |
| `AIUTO_ADMIN_PASSWORD`, `AIUTO_PROFESSOR_PASSWORD`, `AIUTO_STUDENT_PASSWORD`, `AIUTO_AUDITOR_PASSWORD` | Credentials for initial demonstration seeding. Changing these variables does not reset existing account passwords |
| `AIUTO_PASSWORD_LOGIN` | Enables password sign-in by default |
| `AIUTO_STT_DEVICE` | Selects the Faster-Whisper device, with `cuda` as the Compose default. The reference Compose stack still requests a GPU |
| `AIUTO_THEME`, `AIUTO_BRAND_NAME`, `AIUTO_TAGLINE` | Site presentation. Themes are `parthenope`, `classic`, and `high-contrast`. An empty tagline hides that line |
| `AIUTO_PRIVACY_CONTROLLER`, `AIUTO_PRIVACY_CONTACT` | Public institutional controller and contact details |
| `AIUTO_PRIVACY_NOTICE_URL`, `AIUTO_ACCESSIBILITY_STATEMENT_URL` | Optional HTTPS links to approved institutional statements |
| `AIUTO_TRANSCRIPT_DAYS`, `AIUTO_PRACTICE_DAYS`, `AIUTO_AUDIT_DAYS` | Retention settings. Defaults are 0, 180 and 365 days respectively |

An approved PNG, WebP or JPEG logo of up to 1 MiB can be placed at `branding/logo.png`, `branding/logo.webp` or `branding/logo.jpg`. For HTTPS deployment, use the public origin for cookies and origin checks. Permit at least 51 MiB at the proxy for the teaching-material upload route, allowing room for multipart framing around a 50 MiB file.

## Institutional sign-in

Microsoft Entra requires `AIUTO_MICROSOFT_CLIENT_ID`, `AIUTO_MICROSOFT_CLIENT_SECRET` and `AIUTO_MICROSOFT_TENANT_ID`. Google Workspace requires `AIUTO_GOOGLE_CLIENT_ID`, `AIUTO_GOOGLE_CLIENT_SECRET` and `AIUTO_GOOGLE_HOSTED_DOMAIN`. Register the full origin plus `/api/sso/microsoft/callback` or `/api/sso/google/callback` with the respective provider. Suppress callback query strings in reverse proxy access logs.

An operator provisions and links local accounts through `./aiuto identity`. Microsoft uses the verified tenant’s user object ID. Google uses the verified OpenID Connect subject within the approved hosted domain. Local usernames, optional display names, roles and course memberships are maintained in AIuto. After verifying an institutional administrator can sign in, disable password login if institutional policy requires it. See the [README sign-in procedures](../README.md#institutional-sign-in).

## Retention and access

A transcript setting from 1 to 30 days offers per-session consent to retain typed or transcribed answer text. Zero disables retention and prompts maintenance to clear stored transcripts. Practice and audit retention each accept 1 to 3,650 days. Maintenance expires records independently of the inference worker. Recreate both `web` and `maintenance` when changing retention. Institutions should define separate lifecycle and access rules for teaching material, accounts, backups and proxy logs, and provide a human review procedure for disputed feedback.
