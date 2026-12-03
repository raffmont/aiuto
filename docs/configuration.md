# Configuration and institutional governance

AIuto reads deployment settings through Docker Compose. Use `.env.example` as the inventory for a private `.env`. Recreate the affected services after changing their environment. The expected browser origin, local roles and institutional retention policy determine how the application is used.

Appearance, the logo, the authentication mode, SMTP email and the computation policy can also be changed by an administrator under **Settings** and **Computation** in the web interface. Those values are stored in the `site_settings` table and take effect at once. A stored value overrides the `.env` default of the same setting. Until an administrator saves a section, the `.env` values below apply.

| Setting | Meaning |
| --- | --- |
| `AIUTO_PORT`, `AIUTO_ORIGIN` | Published port and exact browser origin, defaulting to `8780` and `http://localhost:8780`. `AIUTO_ORIGIN` can list several origins separated by commas, for example a public address and `http://localhost:PORT` for an SSH tunnel. Sign-in and changes are accepted from any listed origin. The first one decides whether session cookies are Secure and is the base of the SSO redirect URI |
| `AIUTO_BIND` | Host address the web port is published on. The default, `127.0.0.1`, allows loopback access only. `0.0.0.0` publishes on every interface, and Docker’s published ports bypass host firewalls such as ufw. With a non-loopback plain-HTTP origin, browsers block the microphone, passwords travel unencrypted and SSO is refused, so prefer an HTTPS reverse proxy |
| `AIUTO_DB_PASSWORD` | PostgreSQL password shared with the services that connect to the database |
| `AIUTO_ADMIN_PASSWORD`, `AIUTO_PROFESSOR_PASSWORD`, `AIUTO_STUDENT_PASSWORD`, `AIUTO_AUDITOR_PASSWORD` | Credentials for initial demonstration seeding. Changing these variables does not reset existing account passwords |
| `AIUTO_PASSWORD_LOGIN` | Default for password sign-in. **Settings → Authentication mode** overrides it, and also enables or disables each configured provider |
| `AIUTO_STT_DEVICE` | Selects the Faster-Whisper device, with `cuda` as the Compose default. The reference Compose stack still requests a GPU |
| `AIUTO_THEME`, `AIUTO_BRAND_NAME`, `AIUTO_TAGLINE` | Default site presentation, overridden by **Settings → Appearance**. Themes are `parthenope`, `classic`, and `high-contrast`. An empty tagline hides that line |
| `AIUTO_PRIVACY_CONTROLLER`, `AIUTO_PRIVACY_CONTACT` | Public institutional controller and contact details |
| `AIUTO_PRIVACY_NOTICE_URL`, `AIUTO_ACCESSIBILITY_STATEMENT_URL` | Optional HTTPS links to approved institutional statements |
| `AIUTO_TRANSCRIPT_DAYS`, `AIUTO_PRACTICE_DAYS`, `AIUTO_AUDIT_DAYS` | Retention settings. Defaults are 0, 180 and 365 days respectively |

An approved PNG, WebP or JPEG logo of up to 1 MiB can be uploaded under **Settings → Logo**, or placed at `branding/logo.png`, `branding/logo.webp` or `branding/logo.jpg`. An uploaded logo takes precedence over the file. For HTTPS deployment, use the public origin for cookies and origin checks. Permit at least 51 MiB at the proxy for the teaching-material upload route, allowing room for multipart framing around a 50 MiB file.

## Email

SMTP settings exist only in **Settings → SMTP email**: host, port, encryption (STARTTLS, TLS, or none for a local relay), username, password, sender address and name. The password is encrypted with a key derived from `AIUTO_DB_PASSWORD`. If that password changes, enter the SMTP password again. A password is refused with encryption set to none. The `web` service sends queued messages; it is the only service with outbound network access. A failed message is retried up to five times. Message bodies are cleared once sent and after seven days, and outbox rows are removed after 30 days.

Three features use email, each with its own switch: password reset from the sign-in page (link valid for one hour, at most three requests per account per hour), invitations for new accounts (link valid for seven days), and notifications to the person who requested a question or avatar generation job when it finishes or fails. Links work once, are stored only as hashes, and carry the token in the URL fragment so it does not reach proxy logs. Reset links point at the first origin in `AIUTO_ORIGIN`. Email goes only to accounts with an address.

## Avatars and voices

The `avatar` service generates examiner portraits with SDXL base 1.0 on the GPU and locates the mouth with the YuNet face detector. `./aiuto models` downloads these files with the other models, about 7.1 GB more. The service takes an avatar job only when no oral session is live, the queue is not paused and at least 7,000 MiB of GPU memory is free. A session that goes live interrupts a running job, which returns to the queue. The model is unloaded after five idle minutes. **Computation → Queue policy** sets the denoising steps (12–60, default 30) and the image size (1024 or 768 pixels). Without the GPU or the model files, the service stays idle and jobs wait. Stylized 3D characters are drawn in the browser and need no model.

Each course can have its own avatar and its own English and Italian voices from the installed Kokoro voice pack (**Courses → Avatar and voice**). Without a choice, the default examiner and the voices `af_heart` (English) and `if_sara` (Italian) are used. Lip sync runs in the student's browser: it derives mouth shapes from the synthesized audio, so it needs WebGL 2 and falls back to a simple animated face without it.

## Institutional sign-in

Microsoft Entra requires `AIUTO_MICROSOFT_CLIENT_ID`, `AIUTO_MICROSOFT_CLIENT_SECRET` and `AIUTO_MICROSOFT_TENANT_ID`. Google Workspace requires `AIUTO_GOOGLE_CLIENT_ID`, `AIUTO_GOOGLE_CLIENT_SECRET` and `AIUTO_GOOGLE_HOSTED_DOMAIN`. Register the full origin plus `/api/sso/microsoft/callback` or `/api/sso/google/callback` with the respective provider. Suppress callback query strings in reverse proxy access logs.

An operator provisions and links local accounts through `./aiuto identity`. Microsoft uses the verified tenant’s user object ID. Google uses the verified OpenID Connect subject within the approved hosted domain. Local usernames, optional display names, roles and course memberships are maintained in AIuto. After verifying an institutional administrator can sign in, disable password login under **Settings → Authentication mode** if institutional policy requires it. AIuto refuses the change while no enabled provider is linked to an active administrator. See the [README sign-in procedures](../README.md#institutional-sign-in).

## Retention and access

A transcript setting from 1 to 30 days offers per-session consent to retain typed or transcribed answer text. Zero disables retention and prompts maintenance to clear stored transcripts. Practice and audit retention each accept 1 to 3,650 days. Maintenance expires records independently of the inference worker. Recreate both `web` and `maintenance` when changing retention. Institutions should define separate lifecycle and access rules for teaching material, accounts, backups and proxy logs, and provide a human review procedure for disputed feedback.
