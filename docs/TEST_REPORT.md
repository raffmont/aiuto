# AIuto acceptance report

## Streaming spoken examiner, 4 December 2026

### Changes

- Spoken turns stream over WebRTC (Pipecat 1.17.0 `SmallWebRTCTransport`, aiortc 1.14.0) instead of recorded WAV uploads. Silero VAD ends an answer after `AIUTO_VAD_STOP_SECS` of silence (0.7 s), Faster-Whisper transcribes it in memory, the existing checks and evaluation run unchanged (`process_answer`), and Kokoro speaks the reply sentence by sentence. Speaking over the examiner interrupts it. Every step re-checks the sign-in, the student role, course access and the session revision. Endpoints: `GET`, `POST` and `DELETE /api/exams/{eid}/live`.
- A pinned coturn 4.10.0 service (`turn`) relays the audio on one TCP and UDP port (`AIUTO_TURN_PORT`, default 3478) with four-hour TURN REST credentials. It may reach only the internal `media` network. Browsers use the relay only, so an SSH tunnel can carry the call over TCP. `./aiuto bootstrap` adds `AIUTO_TURN_PASSWORD` to an existing `.env`. Without the relay, the secret or the speech models, the page says why and uses recorded answers.
- Kokoro runs on the GPU (`onnxruntime-gpu` 1.26.0, the last CUDA 12 build, with the CUDA 12.8 runtime, NVRTC, cuFFT and cuRAND wheels; `AIUTO_TTS_DEVICE`, default `cuda`). Its CUDA memory pool is limited to 2 GiB and shrinks after each sentence, and a sentence that fails on the GPU is spoken on the CPU. Silero VAD stays on the CPU.
- Spoken "repeat" and "stop" commands are matched as whole phrases, ignoring case, accents and punctuation, with a few more phrasings ("repeat the question", "puoi ripetere la domanda").

### Defects found during verification and fixed

- A data-channel message whose `type` was not a string raised `TypeError`. Commands now must be strings; covered by a unit test.
- Closing a call from inside a pipeline task could cancel itself before the WebRTC connection was closed. Teardown now runs in its own task and disconnects first; covered by a regression test.
- A silent Web Audio microphone stops producing frames, and Pipecat then forced the end of the answer after one second. The VAD idle timeout now equals the stop delay. The harness adds a −66 dBFS noise floor, like a real microphone.
- Kokoro on the GPU first used an unbounded CUDA pool. After eight English turns, Faster-Whisper failed with "CUDA failed with error out of memory". A 1 GiB pool then fragmented until synthesis failed on turn 11. The pool now shrinks after every run and stops at 2 GiB (no fallbacks in 150 sentences of 3–60 words; 4 with 1.5 GiB). A GPU failure falls back to the CPU. Both behaviours are covered by regression tests.
- Faster-Whisper transcribed the synthetic Italian "Ripeti." as "Repetì.", which was then graded as an answer. Command matching now normalizes accents and accepts "repeti"; covered by a regression test.
- Harness defects, which affected only the measurements: cloned microphone tracks; time measured from the end of the clip instead of the end of speech (trailing silence 578 ms in English, 351 ms in Italian); a double click on **Continue** while it was leaving; a silence check that read the previous session's state and heard the end of the barge-in answer; and a barge-in that started after the short Italian question had ended. The earlier 81 ms barge-in figure was a 150 ms pause between CPU-synthesized sentences, not the interruption; the harness now requires 300 ms of quiet.

### Results on the isolated CPU stack (macOS, synthetic data)

Project `aiuto-live` on loopback port 18796 (relay port 28796). With empty placeholder model files, the call connected through the relay and the synthesis error arrived over the data channel. coturn refused the `private` and `imports` networks as peers. Without model files, the page fell back with "Using recorded answers: Local speech models are missing. Run ./aiuto models and ./aiuto start, or use typed practice." `./aiuto test` passed.

### Results on the reference GPU host (synthetic data, [English](evidence/live-gpu-en.jsonl), [Italian](evidence/live-gpu-it.jsonl), [GPU samples](evidence/live-gpu.csv))

A separate checkout ran the isolated project `aiuto-livecheck` on loopback port 18797 (relay port 28797, media subnet 172.31.47.0/24) with db, migrate, web, maintenance, turn and its own `llm`. Its `.models` was linked to the live checkout's models. Image `aiuto-app:livecheck` `sha256:32711c10346c0c555e4721c45766f23b69ae3a7cb5725c688fffe82725690139`; RTX 4080 SUPER, driver 595.58.03, Docker 29.5.2, Compose 5.1.4. `./aiuto test` passed 80 tests with 3 skipped ([log](evidence/live-tests.txt)). Chrome ran on macOS and reached the stack and the relay through an SSH tunnel, so the media travelled over TURN/TCP. The inputs were Kokoro voices reading a synthetic answer and the commands "Repeat." and "Ripeti."; no person spoke.

Measurement method: the browser measures the time from the end of the injected answer (its last 10 ms window above −40 dBFS) to the first 10 ms window of examiner audio above −40 dBFS. The server measures from the end of speech (Silero stop minus `AIUTO_VAD_STOP_SECS`) to the first sentence handed to the transport. Interruption is measured from the start of the injected speech to the start of 300 ms of examiner silence. Each language had one warm-up turn and 30 measured turns.

| | English | Italian |
| --- | --- | --- |
| End of answer to audible reply, browser (median / p95 / max) | 2,128 / 2,395 / 2,469 ms | 2,212 / 2,430 / 2,469 ms |
| Same, server (median / p95) | 1,748 / 1,869 ms | 1,867 / 1,972 ms |
| Transcription (median / p95) | 192 / 223 ms | 206 / 227 ms |
| Evaluation by the language model (median / p95) | 706 / 784 ms | 793 / 867 ms |
| First sentence synthesis, Kokoro on the GPU (median / p95) | 94 / 132 ms | 105 / 138 ms |
| Spoken repeat to audible question (3 runs) | 1,245–1,305 ms | 1,233–1,604 ms |
| Barge-in to examiner silence (3 runs) | 565–630 ms | 692–910 ms |
| Silence (12 s without an answer) | notice shown, still listening (3/3) | notice shown, still listening (3/3) |
| Reload, then **Repeat / resume** | reconnected live (3/3) | reconnected live (3/3) |
| Stop | no examiner audio afterwards (3/3) | no examiner audio afterwards (3/3) |

The first synthesis after a start took 2,467 ms (CUDA initialization), so the per-sentence maximum is not shown. No synthesis fell back to the CPU, no operation failed, and the web service peaked at 2,158 MiB of GPU memory. The whole GPU peaked at 15,035 of 16,376 MiB, but that includes two language models of about 6 GB each, the isolated project's and the live deployment's.

For comparison, with Kokoro on the CPU (same host, earlier image, [13 English turns](evidence/live-cpu-tts-en-partial.jsonl) before a harness race stopped the run): browser median 2,526 ms, p95 3,738 ms; first-sentence synthesis median 690 ms, p95 1,990 ms; server median 2,134 ms. In the same container, four sentences took 771–1,428 ms on the CPU and 84–104 ms on the GPU.

NF-04 status: not met. Moving Kokoro to the GPU removed about 0.4 s at the median and 1.3 s at p95. The 1.5 s target is still missed by about 0.6–0.7 s. The server's share (about 1.75–1.87 s) is now the 0.7 s end-of-speech wait, transcription and the language model's evaluation. Delivery through TURN/TCP over the SSH tunnel and Chrome's jitter buffer add about 0.35 s.

### Deployment to the reference host

On 4 December 2026 at 14:48 CET, with no active exam session and no queued or running job, the live checkout was updated from `7eae71f` to `17939bc` with `git pull --ff-only` (umask 0002). Before the update, a custom-format `pg_dump` (32 table-data entries in `pg_restore --list`) and a copy of `.env` were stored in a mode-700 directory, and the running images were tagged `aiuto-app:rollback-20261204-1448` (`sha256:d5f840b2…`) and `aiuto-avatar:rollback-20261204-1448` (`sha256:96245a36…`). `.env`, `.models`, `branding/` and the database volume were kept. No model files changed, so `./aiuto models` was not needed.

`./aiuto bootstrap` added `AIUTO_TURN_PASSWORD` to the existing `.env` and rebuilt the images (`aiuto-app:local` `sha256:af5246e2a7bcef8bc4ed0f55fd9c6d768d82127794ae4b634f9888f5ad8a11bf`; `aiuto-avatar:local` unchanged). After `./aiuto start`, all services were running, including the new `turn` relay, and `./aiuto test` passed 80 tests (3 skipped). Checks that create no records: the live examiner reported no unavailability reason. Kokoro loaded with the CUDA provider and synthesized an English and an Italian sentence (2,041 ms for the first, including CUDA initialization, then 93 ms). The relay's TCP port 3478 accepted a connection from outside the host, and the web page answered 200. No session was started on the live stack.

Because `AIUTO_BIND=0.0.0.0`, the relay port 3478 (TCP and UDP) is published on all interfaces, like the web port. It accepts only time-limited credentials from the web service and may relay only to the internal `media` network. Students reaching the site through the SSH tunnel also need `-L 3478:localhost:3478`. The page is plain HTTP, so a browser microphone works only through the tunnel to `localhost`.

To roll back, remove the `turn` container with `docker compose rm -sf turn` (the older Compose file does not define it), tag both rollback images as `:local`, check out `7eae71f` and start without rebuilding. The database schema did not change, so the dump is needed only if data must be restored.

### Not verified

- A physical microphone and a real person's speech in either language (FR-14); the browser used an injected synthetic stream.
- Relay over UDP and through an HTTPS reverse proxy; every call here used TURN/TCP over an SSH tunnel.
- Several simultaneous calls, and a spoken turn while an avatar job holds GPU memory.
- A spoken session on the live deployment; it was checked without creating records.

## Avatars from uploaded pictures and custom voices, 3 December 2026

### Changes

- Administrators can create an avatar from an uploaded JPEG, PNG or WebP picture (up to 10 MiB and 40 megapixels) after confirming the person's consent. The avatar service turns it upright from EXIF, crops a square portrait around the largest face on the CPU and optionally redraws it with SDXL image-to-image. The uploaded picture is deleted when the avatar is ready.
- Administrators can create custom voices from one to ten speech samples, uploaded or recorded in the browser, after naming the speaker and confirming consent. A new `voice` service runs the OpenVoice V2 tone colour converter (MIT) on the GPU. It computes a speaker embedding, which is the only thing stored, and re-voices Kokoro's speech for courses that use the voice. If the converter fails, students hear the base voice.
- Migration 7 adds `avatars.source` and `avatars.consent`, the `uploaded` origin, and the `voices` and `voice_bases` tables. `./aiuto models` pins the converter checkpoint (revision `f36e7ed`, SHA-256 `9652c27e…ab9e`). The student page labels animated photos and custom voices. The Computation page shows the converter's health and model file.

### Defects found during verification and fixed

- `chunks()` in the voice service attached a short final piece of speech to the wrong piece, because `pieces[-2] = …pieces.pop()` evaluates the pop before the index. Found by a unit test; fixed and covered.
- Redraws ran out of GPU memory. `from_pipe` in diffusers 0.43 casts the shared SDXL modules to float32 unless a dtype is given, which doubled their memory and also changed the text-to-image pipeline. The redraw pipeline is now created in float16, with a regression test.
- At strength 0.6, a "cartoon" redraw stayed close to the photograph. Strength is now 0.7 for cartoon and stylized 3D; 0.8 invented features such as glasses in a comparison on the same synthetic portrait.
- The Local models list did not show the converter, and two buttons under the course voice pickers touched. Both fixed.

### Results on the isolated CPU stack (macOS, synthetic data)

Project `aiuto-uploadcheck` on loopback port 18794 (db, migrate, web, maintenance; no model files): `./aiuto test` passed 57 tests, including the database tests for the upload queue and custom voice references.

### Results on the reference GPU host (synthetic data, [evidence](evidence/presentation-gpu.jsonl))

A separate checkout ran the isolated project `aiuto-upcheck` on loopback port 18795 with db, migrate, web (GPU speech models), maintenance, avatar and voice, without its own language model or worker. `.models` was linked to the live checkout's models, and `./aiuto models` added the converter files after verifying the checksums. The converter loaded on the GPU with every checkpoint weight matched. `./aiuto test` passed 61 tests (3 converter tests skipped in the web image), and the converter tests passed in the voice container.

- Uploads: without consent and as a GIF, uploads were refused with 422. An SDXL portrait of an imaginary person, placed off-centre on a 2400 × 1700 canvas and stored sideways with EXIF orientation 6, became a ready portrait in 2.0 s. The face filled 44.5 % of the height (target 45 %) and the mouth was found with confidence 0.93. Redraws took 14.1 s (cartoon, including a 6 s model load) and 8.1 s (stylized 3D), mouth confidence 0.90. The cartoon redraw has a painted rather than flat 2D look.
- Custom voice: two Kokoro `am_onyx` recordings (31 s, labelled synthetic) gave 29.4 s of voiced speech. Without consent, creation was refused with 422. The first voice took 42.5 s, because the 13 candidate base voices were measured once; a second voice took 0.1 s. The chosen bases were `bm_fable` (English) and `im_nicola` (Italian), both male like the speaker.
- Likeness, measured as cosine similarity of speaker embeddings from the converter's own reference encoder on held-out sentences, so not an independent measure: converted speech scored 0.941 (English) and 0.934 (Italian) against the speaker, compared with 0.712 and 0.749 for the base voice alone, 0.25–0.27 for the default voices and 0.986 for the speaker on a new sentence.
- Latency: five previews per voice took 1,234–1,345 ms (`af_heart`) and 1,245–1,948 ms (custom, English), and 1,073–1,407 ms (`if_sara`) and 1,131–1,406 ms (custom, Italian), end to end through the API. Conversion adds about 0.1–0.2 s per sentence at the median.
- A course using the uploaded avatar and the custom voice returned the label `animated` and custom voice flags for both languages. Deleting the voice while in use was refused with 409.
- Lip sync in Chrome (`tests/browser_lipsync.py`, fake microphone): with the uploaded portrait and the custom voice, the mouth region changed on 49 % (English) and 50 % (Italian) of frames while the question was spoken and on none afterwards, at 60 frames per second. The student saw "Photo animated by AI · synthetic voice modelled on a real person" and its Italian equivalent. Every speech request returned 200.
- Screenshots in `docs/images/` were recaptured from this stack, including the new `16-admin-voice-studio.png`. All 15 Mermaid diagrams parsed with Mermaid 11.6.0.

### Deployment to the reference host

On 3 December 2026 at 18:48 CET, with no live session and no pending job, the live checkout was updated from `9bf4551` to `6f06b9b` with `git pull --ff-only` (umask 0002). Before the update, a custom-format `pg_dump` (30 table-data entries in `pg_restore --list`) and a copy of `.env` were stored in a mode-700 directory, and the running images were tagged `aiuto-app:rollback-20261203-1848` (`sha256:2909de09…`) and `aiuto-avatar:rollback-20261203-1848` (`sha256:d1c48ce6…`). `.env`, `.models`, `branding/` and the database volume were kept. `./aiuto models` verified all checksums; the converter files were already present from the check.

After `./aiuto bootstrap` and `./aiuto start` (`aiuto-app:local` `sha256:d5f840b290b4fa8d22b23e2202de7ef9f95d2c17aac5a2b8da7e720c092c3422`, `aiuto-avatar:local` `sha256:96245a361d8a8e371acbab23d0a55bc64e6ae5927a8f67f2f210bac843490532`), migration 7 was applied, the `voice` service loaded the converter on the GPU, and all services were running. `./aiuto test` passed 61 tests (3 skipped), and the converter tests passed in the live voice container. Signed in as the administrator, the voice list (28 English and 2 Italian voices, no custom voices yet), the Computation page (converter healthy on the GPU, model file present), the avatar library and the other console sections answered 200. No records were created on the live stack.

To roll back, first remove the `voice` container with `docker compose rm -sf voice` (the older Compose file does not define it), then restore the dump, tag both rollback images as `:local`, check out `9bf4551` and start without rebuilding. Migration 7 only adds columns, a constraint value and tables.

### Not verified

- Pictures and voices of real people. All inputs were synthetic, and likeness to a real speaker was not judged by listeners.
- Recording samples in the browser with a physical microphone; the recorder needs HTTPS or localhost and was not exercised.
- A spoken turn with a custom voice while the language model also runs; on the reference host this depends on GPU memory left by other workloads.

## Administration console, course avatars and voices, 3 December 2026

### Changes

The administrator interface became a console with a dashboard and six top-bar sections: Settings (theme, name, tagline, logo, authentication mode, SMTP), Accounts (with email, invitations, course links and deletion of unused accounts), Courses (restore, deletion of unused courses, avatar and voice per course, avatar studio), Moodle integration, Computation (GPU telemetry, services, queue policy, models, jobs) and Analytics (performance, usage, audit log). Migration 006 adds stored settings, the logo, account email and one-time tokens, the email outbox, avatars, course presentation, service heartbeats and metrics. A new `avatar` service generates portraits with SDXL base 1.0 and locates the mouth with YuNet. Lip sync runs in the browser from the synthesized audio.

### Defects found during verification and fixed

- The avatar picker drew each character at 130 px inside an 84 px card, overlapping its label (CSS).
- A voice preview or course voice change without the voice pack returned 422 "Choose an installed voice" instead of 503 with the install command. Regression test `test_voice_checks_answer_503_when_the_voice_pack_is_missing`.
- Every avatar job failed with `AttributeError`: diffusers 0.43 has no `StableDiffusionXLPipeline.enable_vae_tiling`. Tiling is now enabled on the VAE. Regression test `test_pipeline_setup_uses_the_diffusers_043_interface`. Unexpected failures are now logged with a traceback, and the unload message names its reason.
- A cartoon prompt produced a full-figure image whose face was 21 % of the height, too small to animate. The cartoon template now asks for a close-up, and the service crops any portrait whose face is small to head and shoulders before locating the mouth. Regression tests `test_small_faces_are_reframed_to_head_and_shoulders` and `test_reframing_stays_inside_the_image`.
- A job that started with 7 GB free failed with `OutOfMemoryError` when another host process took GPU memory during generation. Out-of-memory now returns the job to the queue, where it waits for free memory again, and fails it after three attempts. Regression test `test_out_of_memory_requeues_the_avatar_job_before_failing_it`.
- The portrait shader drew a faint line across the whole image at mouth height while the mouth was closed, and the open mouth was a hard-edged rectangle wider than the lips with a bright teeth band. The opening is now lens-shaped, closed at the corners, with a shaded interior and softer teeth, and a closed mouth leaves the image untouched. Checked visually on rendered states (closed, three openings, wide, round) for each style.
- Site names and taglines with line breaks would have made every email fail, because email headers cannot contain them. They are now stored on one line. Test assertion added to `test_appearance_requires_a_listed_theme_and_a_name`.
- Display fixes: job table headers wrapping mid-word, the avatar service's "waiting for GPU memory" shown in the healthy colour, utilization shown as "0 / 100 %", and "1 students".

### Results on the isolated CPU stack (macOS, synthetic data)

Project `aiuto-admincheck` on loopback port 18792, CPU mode, image `aiuto-app:admincheck`. `./aiuto test` passed 45 tests. A browser walkthrough as the synthetic administrator opened all six sections and the dashboard, saved a student's course enrollment from Accounts, and opened every tab of Courses, Moodle integration and Analytics. Without models, the Computation page listed every model file as missing. The voice preview returned 422 there before the fix; the 503 answer afterwards is covered by the regression test, not by a browser run. An endpoint probe (synthetic accounts and courses) checked settings validation, the sign-in lockout guard, SMTP password handling, deletion refusals with history, invitations and resets, and role checks on the `/api/admin` routes.

### Results on the reference GPU host (synthetic data)

`./aiuto models` downloaded and verified the pinned SDXL base 1.0, fp16 VAE and YuNet files into the live checkout's `.models` (6.7 GB for SDXL). A separate checkout ran the isolated project `aiuto-avcheck` on loopback port 18793 with db, migrate, web (GPU, speech models), maintenance and avatar, without its own language model or worker. Images: `aiuto-app:avcheck` `sha256:b20b02634786ac244b9c2de54b205805ef5880947d4171fc464e5a9c41bb69c7`, `aiuto-avatar:avcheck` `sha256:9d215900c674219096c64358a23c5faf1d9cd90aa05e1707235f5ff5c3673605`. `./aiuto test` passed 45 tests there.

- Generation: photorealistic, cartoon and stylized 3D portraits from synthetic descriptions of imaginary characters were each generated at 1024 px and 30 steps in 6–7 s on the RTX 4080 SUPER, after about 2 s to load the model. YuNet found the face in each, with detector confidence 0.81–0.91. The model unloaded five minutes after the last job, leaving a 308 MiB CUDA context.
- Memory guard: while another user's training process held 7.4–9 GB of the GPU, the service reported "waiting for GPU memory" and started nothing. The queued jobs ran once the memory was free. One job that started just before another process took memory failed with `OutOfMemoryError`, which led to the requeue fix above.
- Lip-sync analysis on real Kokoro output (`af_heart`, `am_adam`, `if_sara`; synthetic sample sentences), using the bundled frontend code in Node: mouth opening correlated 0.80–0.88 with the signal level, lagged it by 10 ms (shown 30 ms early, so it leads by about 20 ms), stayed near closed in silence (mean opening 0.04–0.12) and closed 1.8–2.8 times per second.
- Lip sync in Chrome (`tests/browser_lipsync.py`, fake microphone, [evidence](evidence/lipsync-gpu.jsonl)): with the generated photorealistic avatar and the course voices (English default, Italian `im_nicola`), the mouth region changed on 66 % (English) and 63 % (Italian) of frames while the question was spoken and on none of the frames afterwards, at 60 frames per second. The "AI-generated avatar" label was shown. With the procedural Amber examiner, 71 % of speaking frames changed and none of the silent ones changed except one, and no label was shown. Every speech request returned 200.
- Screenshots in `docs/images/` were recaptured from this stack with `scripts/screenshots.py`. All 14 Mermaid diagrams in the README, `architecture.md` and `diagrams.md` parsed and rendered with Mermaid 11.6.0 in Chrome.

### Deployment to the reference host

On 3 December 2026 at 13:09 CET, with no live session and no queued job, the live checkout was updated from `b5d44e1` to `8c4efdb` with `git pull --ff-only`. Before the update, a custom-format `pg_dump` (23 table-data entries in `pg_restore --list`) and a copy of `.env` were stored in a mode-700 directory outside the checkout, and the running image was tagged `aiuto-app:rollback-20261203-1309` (`sha256:3eac523ca87f06e34ac5e4d4de8d2c06dc611182a345b7616a46aad55371cf1b`). `.env`, `.models`, `branding/` and the database volume were kept.

The first `./aiuto start` failed: the migration container could not read `backend/db.py`. The pull had run in the same shell as the backup's `umask 077`, so files it wrote were owner-only and were copied that way into the image. Read permission was restored on the tracked files and their directories, and the images were rebuilt. The installation guide now limits the `umask` to a subshell around `pg_dump`.

After the rebuild (`aiuto-app:local` `sha256:2909de096766e1976acec72f77034eb2f31804de1472a90a4dced568895d6c0d`, `aiuto-avatar:local` `sha256:d1c48ce682a4c44a72d1401e9fd3f8a7e0f6ffe882005a79aac2e3928081439a`), migration 6 was applied and all services were running. `./aiuto test` passed 45 tests on the deployed image. Signed in as the administrator, the dashboard, settings, computation, avatars, voices, courses, Moodle and log endpoints all returned 200. The existing theme, courses and audit log were preserved, and the avatar service reported idle with its model installed and 9.6 GB of GPU memory free.

To roll back, restore the dump into the database, then run `docker tag aiuto-app:rollback-20261203-1309 aiuto-app:local`, check out `b5d44e1` and start without rebuilding. Migration 6 only adds tables and columns.

### Not verified

- Email delivery through a real SMTP server. The outbox, token handling and the test-message route were exercised without a reachable server.
- Microsoft and Google sign-in toggles against real providers; only the lockout guard was tested.
- Lip sync with a physical microphone and speaker, and perceived naturalness by human viewers. The browser check measures mouth movement against the speaking state, not perceived synchrony.
- Avatar generation while the live stack's language model is answering. On the reference host both fit only while the speech models and other workloads leave at least 7 GB free.

## Public address and tunnel origins, 3 December 2026

With `AIUTO_ORIGIN=http://193.205.230.76:8270`, a sign-in through an SSH tunnel at `http://localhost:8270` returned 403 "Invalid request origin", so voice practice was unreachable on the reference host. `AIUTO_ORIGIN` now accepts a comma-separated list. Sign-in and authenticated changes are accepted from any listed origin. The first origin still decides the Secure cookie attribute and the SSO redirect URI, and the smoke and load harnesses send it.

The image `sha256:271e61bea465008ececd7b9656fa53c667c068ab706294787a27bf7aca8f9e3f` was built on macOS 26.6.2 arm64 and run as the disposable CPU project `aiuto-origincheck` on loopback port 18791, with `AIUTO_ORIGIN=http://localhost:18791,http://127.0.0.1:18791` and freshly seeded synthetic accounts. `./aiuto test` passed 26 tests, including the three new origin tests. Admin sign-in returned 200 with either listed origin and 403 with `Origin: http://193.205.230.76:8270`. The project and its volume were then removed.

On the reference host at 08:05 Europe/Rome there were no live sessions and no queued or running jobs. A private custom-format dump (834,638 bytes, 23 table-data entries in `pg_restore --list`) and a copy of the previous `.env` were written to a new mode-700 directory, and the image `sha256:32a3b7c5d2520052c500516f623025c9e8739c4e708976bdd73f7678b65da230` was tagged `aiuto-app:rollback-20261203-080516`. After `git pull --ff-only` to `e73ad0d`, `.env` was set to `AIUTO_ORIGIN=http://193.205.230.76:8270,http://localhost:8270`. `./aiuto bootstrap` built `sha256:3eac523ca87f06e34ac5e4d4de8d2c06dc611182a345b7616a46aad55371cf1b`, and `./aiuto start` reported db, llm, web, worker and maintenance healthy. The release contains no migration. On the deployed image, `./aiuto test` passed 26 tests. From an external workstation, health returned 200. A sign-in attempt for a nonexistent account returned 401 with either listed origin and 403 with `http://localhost:8780`. The owner then signed in as admin in a browser at `http://localhost:8270` through an SSH tunnel and reported that it worked. Voice practice through the tunnel was not checked in this release.

Rollback: restore the saved `.env` and run `docker tag aiuto-app:rollback-20261203-080516 aiuto-app:local && ./aiuto start`. The database needs no restore.

## Network publication on Rainbow, 3 December 2026

Commit `fa704b8` added `AIUTO_BIND`, whose default keeps loopback, and fixed the session state diagram in `architecture.md`, which did not parse. All 12 Mermaid diagrams in the README, `architecture.md` and `diagrams.md` then parsed with Mermaid 11.4.1. At 03:09 Europe/Rome, the reference host had no live sessions. A private database dump (23 table-data entries) and a copy of the previous `.env` were written to a new mode-700 directory, and the image was tagged `aiuto-app:rollback-20261203-030906`. After `git pull --ff-only`, `.env` was set to `AIUTO_BIND=0.0.0.0`, `AIUTO_PORT=8270` and `AIUTO_ORIGIN=http://193.205.230.76:8270`. `./aiuto bootstrap` and `./aiuto start` kept the image `sha256:32a3b7c5d2520052c500516f623025c9e8739c4e708976bdd73f7678b65da230` and republished web on `0.0.0.0:8270`. `./aiuto test` passed 23 tests.

From an external workstation, `http://193.205.230.76:8270/api/health` and the index returned HTTP 200. A sign-in attempt for a nonexistent account with the new origin returned 401. The same request with the former `http://localhost:8780` origin returned 403, and port 8780 did not answer. Because the origin is plain HTTP on a public address, browsers block microphone access, so voice practice is unavailable there. Passwords are not encrypted in transit, and Microsoft or Google sign-in is refused. Typed practice and the professor workspace remain available. Docker's published port bypasses ufw. Which networks can reach port 8270 depends on the institutional firewall, which this check did not inspect.

Rollback: restore the saved `.env` (or set `AIUTO_BIND=127.0.0.1`, `AIUTO_PORT=8780` and `AIUTO_ORIGIN=http://localhost:8780`) and run `./aiuto start`.

## Harness release on Rainbow, 3 December 2026

Commit `4e86385`, merged as [raffmont/aiuto#1](https://github.com/raffmont/aiuto/pull/1), was deployed to the reference host at 03:03 Europe/Rome. Before the update, the live checkout was clean on `main` at `9f38c7c`. There were no live sessions and no queued or running jobs. A private custom-format dump (834,638 bytes) was written to a new mode-700 directory, and `pg_restore --list` read its 23 table-data entries. The running image `sha256:db20c046c08d0a34519fc018cc7447ca9af3551f7fd652498188986d759d1c77` was tagged `aiuto-app:rollback-20261203-030315`.

`git pull --ff-only` advanced the checkout to `4e86385` and kept `.env`, `.models`, `branding/` and the database volume. `./aiuto bootstrap` built `sha256:32a3b7c5d2520052c500516f623025c9e8739c4e708976bdd73f7678b65da230`. `./aiuto start` reported db, llm, web, worker and maintenance healthy. The release contains no migration.

On the deployed image, `./aiuto test` passed 23 tests, and loopback health and index returned HTTP 200. `./aiuto generation sheet` and `./aiuto load --help` responded without writing records. No harness that creates records ran against the live database. The model-dependent and physical-microphone runs still wait for the maintenance window described below.

Rollback: `docker tag aiuto-app:rollback-20261203-030315 aiuto-app:local && ./aiuto start`. The database needs no restore, because no migration ran.

## Acceptance harnesses on 3 December 2026

This change turns the checks that were not executed on 2 December into repeatable harnesses. It runs every part that does not need a person or the GPU host. All inputs were synthetic. The run used macOS 26.6.2 arm64 with Docker Engine 28.5.2 and Compose 2.40.3. It ran as the Compose project `aiuto-review`, created by `scripts/isolated review 18790 --cpu`, with db, migrate, web and maintenance, its own volume, loopback port 18790 and no model files. The final image was `aiuto-app:review` at `sha256:18949539b281d74127b1e57eb3e8a73d4585ec27ad40409755d63edd9e0c6f6d`. The browser was Playwright Chromium headless shell 159.0.8154.6. The workspace has no Git metadata.

### Changes

| Area | Before | Now |
| --- | --- | --- |
| Isolated stacks | Manual env file and override, described in prose | `scripts/isolated NAME PORT [--cpu]` writes a private env file and override and prints the Compose variables. It refuses the live name and port and warns about low free GPU memory. |
| Physical microphone (FR-14, FR-15, NF-04 client) | No procedure. Browser checks used a fake device and stub responses. | `scripts/mic_session.py` opens a visible browser for a consenting participant and records the state sequence, the time from upload to audible playback, the delay from interrupt to pause, and operator confirmations. It stores no audio, transcripts or feedback text. It stops any session it leaves open, because a live session blocks every other student. |
| UI walkthrough on the host (FR-09, FR-10, NF-09, NF-11) | `tests/browser_check.py` covered navigation and oral launches only. | `scripts/walkthrough.py` drives both workspaces and the auditor view by keyboard and mouse through 22 steps and refuses the live port. |
| Question generation (FR-06–FR-08, FR-20) | `smoke generation` checked one English job. | `./aiuto generation run` covers all five types in both languages with timings, model flags and structural checks. `--cancel-running` checks cancellation during inference. `sheet` produces the professor review CSV. A timed-out job is canceled. |
| Moodle import (FR-11) | Hard-coded seed counts. It always exported from the default project and masked the container's exit status. | Expected questions come from the artifact. Moodle's own XML writer re-exports them and compares name, type, text and fractions. `--xml` imports any downloaded artifact and `--course` selects a course. The script uses the selected Compose project, reports install failures, accepts an optional `MOODLE_SHA256` and cleans up. |
| Load and latency (NF-04 server, NF-05) | Only the sequential benchmark and one soak session | `./aiuto load` runs concurrent student and professor reads, simultaneous session admission, and optional typed or synthetic-speech turns. It deactivates its accounts afterwards. |
| Soak check | Looked up the seed course through the professor, which fails after reassignment | Uses the shared `seed_course` helper, which looks it up through the student enrollment. Covered by a regression test. |

### Results on the isolated CPU stack

- `./aiuto test`: 23 tests passed. Five were new: percentiles, pairing of microphone events, the review sheet, structural item checks and the seed-course lookup ([log](evidence/harness-tests.txt)).
- Walkthrough: all 22 steps passed ([steps](evidence/harness-walkthrough.jsonl)).
  - The skip link and every keyboard target showed `:focus-visible`. Professor tabs needed 1–4 Tab presses each.
  - A failed sign-in showed "Incorrect username or password". Approval without a rationale showed the validation message. The draft → approved → published → retired lifecycle and a rejected revision completed in the UI, and the audit trail listed each action.
  - A UI-queued job was canceled. The auditor had no Generate tab and no New question button.
  - Students saw both formative labels and the synthetic-course label, and the written preview listed 8 questions without the retired one.
  - Typed practice showed the 503 message "Local evaluation unavailable…" because no model was present.
  - Pages at 320 CSS px had no horizontal scroll. The privacy export downloaded valid JSON.
- Load, 4 synthetic students and 1 professor for 20 s ([records](evidence/harness-load.jsonl)): all 5,565 read requests returned 200. Student read p95 was 28–59 ms and the professor dashboard p95 was 56 ms. Of four simultaneous starts, one was admitted and three returned 409, so NF-05 remains FAIL at one live session. Typed turns returned 503 (no model), and the harness recorded them without latency values.
- Generation without a worker: the job did not finish within the 5 s test timeout and was canceled. The review sheet converted a synthetic record. No drafts were generated.
- Microphone rehearsal with `--synthetic` in English and Italian ([records](evidence/harness-mic-rehearsal.jsonl)): the speech endpoint returned 503 and the harness recorded "Local speech is temporarily unavailable." It also recorded `reached_end: false` and `stopped_by_harness: true`, and no session was left live. This verifies the harness, not FR-14.
- Moodle 4.5.4 (Build 20250414) natively imported the synthetic course export: 12 questions as 6 essay, 4 multiple-choice and 2 true/false, matching the counts in the artifact. Moodle's own XML writer re-exported them, and the name, type, question text and answer fractions matched the artifact for every question ([record](evidence/harness-moodle.jsonl)). The downloaded source archive's SHA-256 was `cf5045f738e4984dfe7be40e8d01a89da6614fcf32c5e1504496ea42cd21624e`. GitHub does not guarantee byte-identical archives, so `MOODLE_SHA256` is optional. No deliberately mismatched artifact was run, so the mismatch branch is unexercised.

### Still to execute on the GPU host

These require the model stack, a person or both. Their statuses in the tables below are unchanged:

1. FR-14/FR-15/NF-04 client: `mic_session.py` with one consenting participant per language on a model-enabled isolated stack, through an SSH tunnel to its loopback port.
2. FR-06–FR-08: `./aiuto generation run --languages en it` then `./aiuto generation sheet`, followed by an independent professor review of the CSV. FR-20: `./aiuto generation run --cancel-running`.
3. NF-04 server, NF-05: `./aiuto load --students 4 --seconds 60 --turns 30 --voice` with `nvidia-smi` sampling.
4. FR-09/NF-11 on the target: `walkthrough.py --generation` against the host's isolated stack.
5. FR-11 on the candidate artifact: `scripts/test-moodle --xml` with the Question bank export after review.
6. NF-10 remains blocked on independent human ratings.

`scripts/host-acceptance` runs items 1–4 and the seed-export Moodle check in one maintenance window. It was exercised on this workstation with `--dry-run` and with a stub `docker` whose build step failed. After that failure, it removed the isolated project `aiuto-accept` and then restarted and tested the live stack without the isolated Compose variables. It has not yet run on the host.

## Review, fixes and target upgrade on 2 December 2026

All inputs in this run were synthetic. A CPU-only check ran on macOS arm64 with Docker Engine 28.5.2 as the separate Compose project `aiuto-review` (db, migrate, web and maintenance, loopback port 18790, own volume, no model files). Image `aiuto-app:review` was `sha256:ab284d21a34581b0c3f135e188b491128820c3f87a6961f0165f751f9deafb7f`. The workspace had no Git metadata; the published branch identifies the tested snapshot.

### Defects found and fixed

| Area | Observed before | Change | Verification |
| --- | --- | --- | --- |
| Spoken prompt | `GET /api/exams/{eid}/speech/{rev}` returned an unhandled 500 when Kokoro assets were missing | Synthesis failures and empty text return 503 or 409 with a usable message; state is unchanged | Probe: 503 with hint ([probe](evidence/review-probe.txt)) |
| Answer evaluation | A truncated or non-JSON model reply failed the turn without the retry applied to invalid decisions | `evaluate` retries malformed output once | New unit test `test_malformed_model_output_is_retried_once` |
| Audio decoding | The PyAV resampler was not flushed, dropping the final samples of every 44.1 kHz answer (15,984 of 16,000 for a 1 s tone) | Flush the resampler after decoding | New unit test, exact 16,000 samples |
| Source upload | PDF, text and Moodle parsing ran inside the course row lock, blocking course writes during long imports; non-UTF-8 text produced a raw codec error | Parse first, then re-check access and write in a short transaction; clear UTF-8 message | Probe: Moodle fixture 200, damaged PDF 422, non-UTF-8 text 422 |

### Results

- `./aiuto test` equivalent on `aiuto-app:review`: 18 tests passed ([log](evidence/review-tests.txt)).
- API probe with the seeded synthetic course: typed answer without a model returned 503 and restored the turn to `asking`; stop, voice start, listen and invalid audio (422) behaved as specified; dashboard, personal-data export, Moodle import with the flagged matching item, invalid structure parent and source mapping (409) and generation without mapped sources (422) matched the API description ([probe](evidence/review-probe.txt)).
- Screenshots in `docs/images/` were captured from this stack with `scripts/screenshots.py` ([tour](user_interface.md)). The six Mermaid diagrams in [diagrams and schemas](diagrams.md) were written from `compose.yaml`, migrations 001–005, `backend/exams.py`, `backend/bank.py` and `backend/worker.py`, and each parsed and rendered with Mermaid 11.4.1 in Chromium.

### Target upgrade

The reference host (Ubuntu 24.04.4, RTX 4080 SUPER) was upgraded in place as Compose project `aiuto`. A private custom-format dump was written first and its archive index listed, and the running image was tagged `aiuto-app:rollback-20261202-224038`. The code was synchronised without `.env`, models, runtime data or Git metadata. `./aiuto bootstrap` and `./aiuto start` recreated web, worker, maintenance and migrate; PostgreSQL and llama.cpp were not recreated. Migration 005 applied. Health and index returned 200 on loopback, and `./aiuto test` passed 18 tests. A synthetic in-container check synthesised an English sentence (0.97 s), transcribed it (19 words, 1.19 s) and evaluated it with the local model (total 100, 0.64 s) without writing to the database ([deployment](evidence/review-deployment.txt)). A follow-up redeploy changed only `backend/smoke.py`, which now locates the seeded course through the fixture student's enrollment because the course has a new lead professor. Before rebuilding, the database showed no live exams and no queued or running jobs. The image `sha256:db20c046c08d0a34519fc018cc7447ca9af3551f7fd652498188986d759d1c77` passed 18 tests and returned health 200. `python -m backend.smoke voice` then exercised local speech synthesis, Faster-Whisper with the resampler flush, and llama.cpp evaluation through the real API. English training went `ready → asking → listening → follow-up → next → finished` and Italian simulation went `ready → asking → listening → follow-up → finished`, with two scored turns each and no retained transcripts ([voice](evidence/review-voice-gpu.jsonl), [deployment](evidence/review-deployment.txt)). This check created four synthetic practice sessions (two per run) for the fixture student in the synthetic course in the live database. Maintenance deletes them after `AIUTO_PRACTICE_DAYS`. The smoke assertions also show training feedback after each scored turn and simulation feedback withheld until the session finished. That is API-level evidence for FR-17 on this build. The candidate table below is unchanged because no browser or human check ran.

Rollback: `docker tag aiuto-app:rollback-20261202-224038 aiuto-app:local`, restore the dump into a fresh database if migration 005 must be reverted, and `./aiuto start`.

### Not executed in this run

Browser walkthroughs on the target, a spoken session with a physical microphone (FR-14), generation jobs, native Moodle import, load and soak tests, NF-04 latency, and human rating (NF-10) were not repeated. Their status below is unchanged. Apart from the synthetic voice sessions above, no record-creating checks used the live database.

## Implementation refinement on 2 December 2026

This run used synthetic data on macOS 26.6.2 arm64 with Docker Desktop Engine 28.5.2, Compose 2.40.3, Python 3.12.11, PostgreSQL 17.5, and Chromium 158.0.8127.107. The workspace had no Git metadata for recording a commit or dirty state. The final image was `aiuto-app:alignment-p7eti6` at `sha256:047cd633eb234a1e8fe9e3a4dc861df8056158480370ed459c7bf910ce9c5c68`. The bank and review workflow ran on the preceding image, `sha256:2c9f49a1800685a87f2f70d9058b37f8de42d2636e225d781bf6754b4dcde180`, with the same application code and frontend build. The final rebuild added the corrected browser test harness.

The local Compose project `aiuto-alignment-p7eti6` used its own image tag, networks and database volume with port `127.0.0.1:18784`. Only PostgreSQL, migration, web and maintenance were started. The candidate had no GPU, driver or model runtime in this run. The GPU deployment and its assessment data were outside the verification scope. The previous target results below are baseline evidence.

| Reference | SHA-256 |
| --- | --- |
| Formal requirements | `d294047e934858fff31dd5094e42fbebc1313828adbdbfee25d05ce91f3c1ee2` |
| Implementation brief | `8e31286b096cd7deecd439bd46d1f040d6df413186ead6517f72f194c45c62ad` |
| Independent audit protocol | `0bb54d14014ba6b78ef8e785a76ba88fc60b6181fd48ce299aba442b4509cc07` |
| Implementation alignment attachment | `2e3345b9b8b7ea31b6e594893d5e9c07806b4bf87909498021cbaa30862cd37b` |

### Candidate acceptance evidence

| ID | Level | Status | Expected and observed result |
| --- | --- | --- | --- |
| FR-01 | SHALL | PASS | Course ownership, enrollment and role restrictions enforced. Cross-course, unauthorized student and auditor writes were denied. [Bank](evidence/alignment-bank.jsonl), [review](evidence/alignment-review.jsonl) |
| FR-02 | SHALL | PASS | Course, year, topic and objective persisted. The API reloaded the renamed curriculum. [Bank](evidence/alignment-bank.jsonl) |
| FR-03 | SHALL | PASS | Public HTML and supported upload formats imported. Example Domain returned 200, the API imported PDFs and Markdown, and the synthetic review resolved an exact text citation. The version ID, filename provenance and SHA-256 matched the uploaded text. Extraction also passed for UTF-8 text. [Bank](evidence/alignment-bank.jsonl), [operations](evidence/alignment-operations.jsonl), [suite](evidence/alignment-tests.txt) |
| FR-04 | SHALL | PASS | The mixed Moodle fixture imported four supported items and flagged matching. The semantic round-trip passed. [Bank](evidence/alignment-bank.jsonl), [suite](evidence/alignment-tests.txt) |
| FR-05 | SHALL | PASS | The objective reloaded with both mapped sources on the dashboard API. [Bank](evidence/alignment-bank.jsonl) |
| FR-06 | SHALL | NOT_TESTED | Five grounded drafts from the local model are required. No model ran on the candidate. |
| FR-07 | SHALL | NOT_TESTED | Candidate evidence includes Moodle-supported fixture types and unit checks. Generation and quality review across all five types remain outstanding. |
| FR-08 | SHALL | NOT_TESTED | Stub verdicts exercised correct, mismatched, missing, fabricated, insufficient and contradictory citation cases. A candidate model run must check separate grounding, ambiguity and duplicate flags on defective items. [Suite](evidence/alignment-tests.txt) |
| FR-09 | SHALL | PASS | The API approved a reviewed draft, created a child, rejected it and exported the approved parent. An unchecked true/false draft with an exact source citation required an explicit rationale. Professor UI review on the candidate remains unexecuted. [Bank](evidence/alignment-bank.jsonl), [review](evidence/alignment-review.jsonl) |
| FR-10 | SHALL | PASS | Draft and rejected publication failed. Student fields excluded keys and withheld unpublished versions. Database tests confirmed published immutability and preserved historical selections on retirement. [Bank](evidence/alignment-bank.jsonl), [review](evidence/alignment-review.jsonl), [suite](evidence/alignment-tests.txt) |
| FR-11 | SHALL | NOT_TESTED | Candidate export and parser round-trip passed. Native Moodle import of the candidate artifact remains unexecuted. [Bank](evidence/alignment-bank.jsonl), [suite](evidence/alignment-tests.txt) |
| FR-12 | SHALL | PASS | Eight written fixture questions were returned, restricted to the student field allowlist. [Bank](evidence/alignment-bank.jsonl) |
| FR-13 | SHALL | PASS | Chromium launched both modes in both languages through the real exam API. Speech responses were stubbed. [Browser](evidence/alignment-browser.jsonl) |
| FR-14 | SHALL | BLOCKED | A consenting participant with a physical microphone and speaker is needed for each language. Chromium used synthetic audio and stub responses. |
| FR-15 | SHALL | NOT_TESTED | Chromium discarded late speech after repeat, interrupt, stop and reload. An injected silence result restarted capture, and a delayed answer response after stop was discarded. Real local audio and spoken commands remain unexecuted. [Browser](evidence/alignment-browser.jsonl) |
| FR-16 | SHALL | PASS | Server-side score validation returned 75/100 for the known rubric and rejected negative, out-of-bounds, Boolean and extra values. [Suite](evidence/alignment-tests.txt) |
| FR-17 | SHALL | NOT_TESTED | Immediate training feedback and deferred simulation feedback require completed candidate evaluation turns. |
| FR-18 | SHALL | NOT_TESTED | Candidate avatar and voice-only behavior were outside the targeted browser race assertions. |
| FR-19 | SHALL | NOT_TESTED | Verify that a completed candidate workflow updates authorized professor analytics. |
| FR-20 | SHALL | NOT_TESTED | Database scheduling tests passed for live priority and canceled-job exclusion. Persistent cancellation during actual model inference was unexecuted. [Suite](evidence/alignment-tests.txt) |
| FR-21 | SHALL | NOT_TESTED | Fresh migrations, seed, build, stop, restart and backup recovery passed in the CPU project. The full model-enabled bootstrap and start remain unexecuted. |
| NF-01 | SHALL | NOT_TESTED | Candidate database port stayed private. The model service and local inference engines were outside this run. |
| NF-02 | SHALL | NOT_TESTED | The existing license inventory remains available. No fresh package or model license audit ran. |
| NF-03 | SHALL | NOT_TESTED | The 20-minute oral session with target GPU telemetry was unexecuted. |
| NF-04 | SHOULD | NOT_TESTED | End-of-turn to audible playback, interruption to audible cessation, and GPU peak were unmeasured. The run did not collect 30 measured turns per language. |
| NF-05 | SHOULD | FAIL | The API admitted one active session and returned 409 to a second enrolled student. The second student could start after the first stopped and could not read the first student's session. Four-session load and GPU contention were unexecuted. [Operations](evidence/alignment-operations.jsonl) |
| NF-06 | SHALL | NOT_TESTED | Cross-course, role, CSRF, private URL and XML DTD checks passed. Fresh coverage of rendered imported text, untrusted model inputs and deployment secret protection remains incomplete. [Bank](evidence/alignment-bank.jsonl), [suite](evidence/alignment-tests.txt) |
| NF-07 | SHALL | NOT_TESTED | Candidate consent, transcript expiry, export and deletion with evaluated answers remain unexecuted. |
| NF-08 | SHALL | PASS | Chromium used localhost with microphone access. Compose published only the web port on loopback. [Browser](evidence/alignment-browser.jsonl) |
| NF-09 | SHALL | NOT_TESTED | The data and logs are labeled synthetic. A candidate UI check of all formative-only labels remains unexecuted. |
| NF-10 | SHOULD | BLOCKED | No independent human ratings were available. Sample size and rater count were zero. MAE, weighted kappa and the unsupported-claim rate are unmeasured. |
| NF-11 | SHALL | NOT_TESTED | A fresh keyboard and error walkthrough across both workspaces remains unexecuted. |
| NF-12 | SHALL | PASS | The pinned build completed, the PostgreSQL volume survived restart, and a custom-format dump restored into a separate database with 12 active publications and six synthetic exam records. Model checksum verification is baseline evidence. |

### Commands and verdicts

- Isolated project setup used a private synthetic env file, a separate app image tag for every app service, and a Compose override that removed GPU reservations and bind mounts from web. `docker compose config --format json` confirmed isolation before launch. `docker compose build web`, `docker compose up -d --wait db migrate web maintenance`, `./aiuto seed`, `./aiuto status`, `./aiuto stop`, and the repeat `up` and seed succeeded. `./aiuto test` passed all 13 tests after the final rebuild. The Docker and local frontend production builds passed with Vite's existing large-chunk warning. `pg_dump -Fc` and `pg_restore --exit-on-error` ran against separate synthetic databases in that project.
- `docker compose exec -T web python -m backend.smoke bank` passed. The separate API review used a synthetic source, checked approval and publication statuses, and compared the student projection before publication, after publication and after retirement. `AIUTO_BROWSER_URL=http://localhost:18784 python3 -u tests/browser_turn_races.py` read the private synthetic env file from stdin and passed all four cases with Chrome. Credentials and the disposable dump are excluded from the evidence.
- **Full acceptance — not achieved.** Run the remaining SHALL scenarios on the candidate GPU build with model checksums, target telemetry and consenting participants. Pipecat SmallWebRTCTransport with Silero turn detection and streaming TTS, and the SQLAlchemy/Alembic migration decision, remain open. No architecture deviation was approved in this run.
- **Demo readiness — NOT READY under the supplied criteria.** The same-build professor review to Moodle export and spoken student exam with professor analytics was unexecuted. Run it on a model-enabled isolated stack and repeat the remaining security and privacy checks. Live institutional sign-in and GDPR review still require institutional participation.
- **SHOULD targets.** NF-04 was unexecuted. Measure client playback and interruption on the target with 30 turns per language after warm-up, separate stage timings and GPU telemetry. NF-05 misses the two- and four-session target under the one-session constraint. Test progressively if concurrency is implemented. NF-10 is blocked on qualified independent ratings of held-out bilingual answers.

## Baseline target evidence

Target checked on 2 December 2026 in Europe/Rome. The host ran Ubuntu 24.04.4 LTS x86-64, Docker Engine 29.5.2, Compose 5.1.4 and an RTX 4080 SUPER with 16,376 MiB VRAM. All assessment content and automated audio in the run were synthetic. PASS means the stated evidence was observed. FAIL means a check ran and missed its criterion. BLOCKED means a required external input was unavailable. NOT_TESTED means the check was not executed.

| ID | Status | Observed evidence |
| --- | --- | --- |
| FR-01 | PASS | Separate professor ownership, student enrollment, and auditor write-denial checks. |
| FR-02 | PASS | Created, renamed, and reloaded a course, year, topic, and objective in the fresh-checkout database. |
| FR-03 | PASS | Imported public Example Domain HTML (HTTP 200), uploaded HTML, Markdown and PDF, and checked UTF-8 text extraction. Sources persist immutable snapshots with SHA-256. |
| FR-04 | PASS | Mixed fixture imported four supported questions and flagged the matching question. Semantic round-trip matched. |
| FR-05 | PASS | Updated the mapped sources and reloaded the objective and coverage view. |
| FR-06 | PASS | CUDA llama.cpp produced five drafts in job 4. Each had a weighted rubric and exact source evidence. All remained drafts. |
| FR-07 | PASS | Job 4 produced oral, single, multiple, true/false and essay drafts. Validation rejected out-of-range rubric weights and inconsistent option sets. |
| FR-08 | PASS | Separate exact evidence, grounding, ambiguity and duplicate flags appeared. Draft 20 duplicated draft 19 and was flagged. Defective fixtures independently flagged an unsupported answer and an ambiguous pronoun. The verifier remains advisory. |
| FR-09 | PASS | Tests approved a reviewed draft, created a child version, rejected the child, and verified the parent export. |
| FR-10 | PASS | Draft and rejected version publication were denied. Retirement removed the version from new student results. Database tests confirmed it preserved an existing session selection and blocked changes to approved content. |
| FR-11 | PASS | Local semantic round-trip passed. A disposable Moodle 4.5.4 instance imported all 12 published seed items. Native type counts were six essays (including converted oral items), four multiple-choice items, and two true/false items. |
| FR-12 | PASS | Student written API returned eight published fixture questions with a field allowlist. Chromium displayed the questions. |
| FR-13 | PASS | Chromium launched English training and Italian simulation using a synthetic microphone device. |
| FR-14 | BLOCKED | Local question playback, spoken synthetic answers and clarifications, model evaluation and spoken feedback were verified in both languages. A person using a physical microphone in each language is required for the specified acceptance evidence. |
| FR-15 | PASS | Synthetic silent audio returned the listening state. Repeat invalidated prior speech revisions. Chromium reconnected to a persisted session, interrupted playback, and stopped both language sessions. |
| FR-16 | PASS | Known total 75/100; rejected a score above its weight, a negative score, a Boolean, and extra score fields. Local model output was also scored in both languages. |
| FR-17 | PASS | English training disclosed feedback in the active turn. Italian simulation hid it through follow-up and disclosed it at finish. |
| FR-18 | PASS | Chromium displayed the avatar in training and hid it for voice-only simulation. |
| FR-19 | PASS | Professor dashboard reads authorized formative activity and audit records. |
| FR-20 | PASS | Worker logs show the five-step job and cancellation. Database tests confirmed that a queued generation step yields to live evaluation and picks the highest-priority eligible job. |
| FR-21 | PASS | Docker Compose built and started on the target. An independent Git checkout built and passed web/database, fixture, and course workflows against a fresh PostgreSQL volume. |
| NF-01 | PASS | llama.cpp, Faster-Whisper and Kokoro ran using checksum-verified local weights. Database and model ports are private. |
| NF-02 | PASS | Runtime and model inventory records licenses and the NVIDIA exception. |
| NF-03 | PASS | One synthetic English training session stayed active for 1,200.02 seconds and finished with four scored turns, including follow-ups. Host GPU sampling ran throughout the session. |
| NF-06 | PASS | Cross-course and role denials, invalid CSRF token, private URL and XML DTD rejection, plain-text rendering, and .env mode 0600. |
| NF-07 | PASS | Under the default policy, four scored turns retained zero transcripts. With consent and a one-day setting, four scored turns retained transcripts with expiry timestamps. Student deletion cleared all four. The deployed setting was restored to zero. |
| NF-08 | PASS | Chromium recognized the SSH-tunneled localhost URL as secure. Only the web port is published on host loopback. |
| NF-09 | PASS | Browser showed the synthetic course label and formative-only footer. |
| NF-11 | PASS | Browser smoke verified keyboard access to Skip to content, navigation labels, written preview and both examination entry points. |
| NF-12 | PASS | Image digests, Python and npm locks, and model checksums were verified. A PostgreSQL dump restored into an isolated database with all 12 active fixture publications. |

## SHOULD targets

- NF-04. The tuned server benchmark processed 30 synthetic turns per language. Median / p95 were 1.284 / 1.390 s in English and 1.434 / 1.928 s in Italian. The GPU peak was 8,966 MiB. The server measurements cover transcription, model evaluation and speech synthesis. The benchmark preceded the final clarification and empty-coaching fixes. The benchmark excludes browser capture, network transfer, and time to audible playback. One Chromium interrupt check transitioned the audio element to paused in 0.4 ms. The full browser response latency and physical audio-stop timing remain unverified.
- NF-05. Two- and four-session targets are untested. This prototype limits simultaneous oral sessions to one.
- NF-10. No independent human ratings were available. Weighted kappa, MAE and independent unsupported-claim rate remain unmeasured.

Full formal acceptance requires resolution of the outstanding SHALL checks. See [raw synthetic evidence](evidence/README.md).

## Privacy, accessibility, academic SSO, and branding

Checked on 2 December 2026 in Europe/Rome using Docker Desktop on macOS and an isolated PostgreSQL volume. The account, signing keys, provider settings, course, and answers were synthetic. Verification started the web, migration, database, and maintenance services without GPU or model containers.

| Check | Status | Observed evidence |
| --- | --- | --- |
| Compose build and suite | PASS | Rebuilt the shared image, started the test services, seeded fixtures, and ran `./aiuto test`. All 12 tests passed. The frontend type check and production build passed. |
| Database upgrade | PASS | Applied migration 003 to a separate database at schema version 002. An existing oral session retained voice mode. The seed marker was backfilled, and the fixture seed remained idempotent after its audit record expired. |
| Academic sign-in | PASS | Synthetic RSA-signed ID tokens validated both providers and rejected mismatched issuer, audience, tenant or domain, nonce, expiry, and signing algorithm. A simulated callback verified PKCE setup, rejected a different browser and replay, and issued a role-scoped session for the linked student. The operator CLI created, linked, unlinked, disabled, and re-enabled a synthetic account. Password sign-in returned 403 when disabled. |
| Privacy and retention | PASS | Anonymous export returned 401. The signed-in export downloaded as JSON. With consent, a synthetic typed answer appeared in the export. Withdrawal required CSRF and removed the answer text while preserving the scored feedback. Retention removed aged practice rows, dependent rows, and aged audit entries. |
| Keyboard and reflow | PASS | Chromium at 320 CSS pixels showed no page-wide horizontal scroll on sign-in, the student workspace, and typed practice. Keyboard activation moved focus to main content and then to the practice prompt. The typed session started and stopped without using the microphone or playing audio. The privacy notice, export, and sign-out were usable. |
| Typed answer evaluation | PASS | A synthetic answer reached the shared evaluation path with a stub scorer, returned formative feedback, and rejected a stale retry. |
| Branding | PASS | Chromium loaded the Parthenope-inspired default and rendered custom name and tagline with the alternate themes. Sampled masthead and sign-in button text met 4.5:1 contrast in those themes. The API served a synthetic local logo fixture with the configured image media type. |
| Live academic tenant sign-in | BLOCKED | No authorized Microsoft Entra or Google Workspace tenant registration or test accounts were available. Live consent, provider policy, and HTTPS callback behavior remain unverified. |
| Full accessibility conformance | NOT_TESTED | A complete WCAG 2.2 AA audit, screen-reader walkthrough, forced-colors test, and review of imported content remain outstanding. |
| Model and physical microphone regression | NOT_TESTED | The GPU and model stack was outside this local verification run. The typed-answer calculation used a stub scorer. |
| Institutional GDPR review | BLOCKED | Controller approval of processing purposes, notices, rights procedures, retention and backup policies, and applicable provider agreements or impact assessments requires the institution’s participation. |

## Deployment verification

Deployed on 2 December 2026 in Europe/Rome to `193.205.230.76:/home/rmontella/devel/aiuto`. A restricted pre-deployment database archive passed `pg_restore --list`, and the prior image was tagged for rollback. The running database advanced from migration 002 to 003. Compose reported the web, PostgreSQL and local model services healthy, and the worker and maintenance service running. The app returned HTTP 200 on the server’s loopback socket. All 12 tests passed again on the deployed image.

A synthetic student signed in, read the synthetic course’s written projection, downloaded the protected JSON export, and signed out. A live local-model smoke benchmark completed one synthetic turn in English and one in Italian, covering transcription, evaluation and speech synthesis. The observed server times were 2,472 ms and 1,282 ms, respectively. Physical microphone testing and the full accessibility audit were outside this deployment check. Microsoft and Google tenant settings and institution-specific privacy notice links were unset on the deployed host.

## Administrator and teaching-upload release on Rainbow

The 2 December 2026 release was built on Rainbow from the deployed baseline plus the administrator and upload changes. The local workspace has no Git metadata and contains separate question-bank and student changes. Those changes were excluded from the release. The isolated Rainbow test project used a separate PostgreSQL database and synthetic fixtures.

### Account and course administration

Chromium and HTTP checks covered creating, listing, editing, deactivating, and reactivating synthetic accounts, preserving roles during edit, resetting passwords, and revoking a deactivated account’s session. The checks exercised course creation, reads, title changes, lead and additional professor assignments, lead transfer, and archiving. A former lead lost course access after transfer. A student received only the course ID, title, and synthetic flag. Role and CSRF checks rejected unauthorized requests. A live synthetic practice session blocked archive and account deactivation. After it stopped, archiving hid the course and the student’s personal data export still contained the practice record. A database check confirmed the archived course retained its source, publication, pinned exam question, and archive audit entry.

### Teaching-material upload limit

Synthetic UTF-8 uploads at 9 MiB and exactly 50 MiB succeeded, and extracted text matched the submitted text. A 50 MiB plus one byte file and an oversized chunked multipart request each returned HTTP 413. Chromium displayed the 50 MiB limit in the Sources form. Large PDF, HTML, and Moodle XML extraction was outside this check.

### Deployment on Rainbow

A private pre-deployment database archive passed `pg_restore --list`, and the preceding application image was tagged `aiuto-app:rollback-li5UMQ`. PostgreSQL and the local language-model service kept their running containers. The database advanced from migration 003 to 004. The deployed image was `sha256:dd6b0e3f31b511b14680b4c15cc622364d7b3d539feb0280540ce6d119f2a0eb`. The app’s loopback health endpoint returned HTTP 200 and its site settings reported 50 MiB. All 12 tests in `./aiuto test` passed on the isolated release candidate and again after deployment. The local workspace’s frontend build and its separate 13-test isolated suite also passed. Synthetic account, course, and upload mutations ran in the isolated stack. Live inference, institutional sign-in, and third-party reverse proxies were outside this release check.

## Professor and course directories

The 2 December 2026 verification used the local Compose project `aiuto-admin-directory-check`, with synthetic accounts, a separate PostgreSQL volume and loopback port 18787. The isolated image was `sha256:eebc9ad555fd363245293faf81b49f050b835f5e626fbd7ba063ab50f7cf5634`. The database was seeded under migration 004, then the rebuilt image applied migration 005. The pre-existing professor account remained visible by username. The frontend build and all 13 tests from `./aiuto test` passed.

Chromium displayed the professor and course lists, supported course-title search, and opened the corresponding edit forms. With synthetic professors, case-insensitive search matched a display name containing an accented character and matched a username. The administrator assigned a lead and an additional professor, saved the assignment after filtering the selected person out of view, and removed the additional assignment. The assigned professor gained and then lost course access as expected.

HTTP checks confirmed that the account directory denied professor and student sessions, that the student course list retained its three-field projection, and that omitting an existing display name in an account update preserved it. An explicit null cleared it. All nine documentation files were present with the requested lowercase filenames, and their local links resolved. This check covered the local rebuild and synthetic workflow. It did not run live inference, institutional sign-in, or a new Moodle integration trial.

## Long PDF import

On 2 December 2026, an isolated local Compose project rebuilt image `sha256:b2a3491c678d5c74d5cdeb4b90831bb32379d1d97a565082d6814e5b5c687f06`. All 16 tests passed after rebuilding. Synthetic PDFs verified import past the former 200-page limit, distinct encryption and page-limit errors, and enforcement of a cumulative extracted-text limit across pages.

The user-supplied manuscript was a separate, non-synthetic input. Its unencrypted PDF contained 484 pages and was 15,470,315 bytes. The local Sources upload endpoint returned HTTP 200 and the saved record contained 822,842 extracted characters. The saved source hash matched the original upload and the saved text hash matched a direct extraction of all pages. The manuscript was verified on the local isolated stack. Production deployment, model generation from the manuscript, and OCR were outside this check.

## Long PDF deployment on Rainbow

The live app on Rainbow was still running the previous 200-page importer. On 2 December 2026, Rainbow rebuilt the deployed baseline with the PDF correction and verified the image in an isolated Compose project. A synthetic 484-page PDF returned HTTP 200, stored 869,262 extracted characters, and matched the upload hash. The user-supplied manuscript was verified only in a separate local test.

Rainbow deployed `sha256:0ba6483695000f51bfd809575cbc9883d798d529acfcdc0feb435f3a2816d394`. The app returned HTTP 200 from its health endpoint, the running web container reported the 600-page, 1,500,000-character, and 50 MiB limits, and all 12 tests in Rainbow’s suite passed both before and after the rollout. PostgreSQL and the local language-model service retained their running containers, and the schema version stayed the same. The previous application image was retained as `aiuto-app:rollback-pdf-VnirmB`.
