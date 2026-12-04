# Installation and operation

The reference deployment uses Docker Engine and Docker Compose on a host with a CUDA-capable NVIDIA GPU, an appropriate driver, and NVIDIA Container Toolkit. Python 3 and curl are required by the host tools. Plan for about 14 GB of model weights (7.1 GB of them for the avatar generator and 131 MB for the voice converter) and about 12 GB of container images, in addition to database storage and backups. The GPU needs about 16 GB of memory to run the language model, the speech models and avatar generation; avatar jobs wait while less than 7,000 MiB is free. Image builds and explicit model provisioning require access to their package and artifact registries.

## Provision the application

From the checkout, run:

```sh
./aiuto doctor
./aiuto bootstrap
./aiuto models
./aiuto start
./aiuto status
```

`doctor` reports Compose, the Docker daemon, the GPU and disk availability. `bootstrap` creates a private `.env` when absent, generates initial passwords and builds the application image and the avatar generator image. `models` materializes the pinned inference assets under `.models` and verifies their checksums. `start` checks the required language and speech assets and waits for Compose services. The avatar generator starts without its model files and fails avatar jobs with a message to run `./aiuto models` until they are present. The voice converter likewise answers 503 until its files are present, and courses with a custom voice then use its base voice. PostgreSQL uses a named volume. The migration service applies the pending schema revisions before the application starts.

For a new demonstration stack, run `./aiuto seed` to install synthetic accounts and a course. For an institutional deployment, follow [Configuration](configuration.md) before provisioning users. Run `./aiuto test` after rebuilding or upgrading.

## Access and upgrades

Compose publishes the web service on host loopback unless `AIUTO_BIND` names another address. On a remote host, forward the port from a trusted workstation or use an institutional HTTPS reverse proxy. The browser origin must match one of the comma-separated origins in `AIUTO_ORIGIN`, including scheme and port. Valid local access supports microphone permissions on localhost.

To serve the network directly over plain HTTP, set `AIUTO_BIND=0.0.0.0`, the port, and `AIUTO_ORIGIN=http://HOST:PORT`, then run `./aiuto start`. To keep a tunnel to the loopback port working as well, list both origins, for example `AIUTO_ORIGIN=http://HOST:PORT,http://localhost:PORT`. Over plain HTTP, browsers allow only typed practice and the professor workspace; voice practice needs HTTPS or localhost.

```sh
ssh -N -L 8780:127.0.0.1:8780 -L 3478:127.0.0.1:3478 user@deployment-host
```

The spoken examiner's audio travels over WebRTC through the `turn` relay, which Compose publishes on `AIUTO_TURN_PORT` (default 3478, TCP and UDP) at the same address as the web port. Forward or open that port as well. Through an SSH tunnel the browser relays over TCP; with direct access it uses UDP. If the browser cannot reach the relay, the page tells the student and uses recorded answers, which work over the web port alone. Behind an HTTPS reverse proxy, the relay port is not proxied: open it on the host's firewall, or set `AIUTO_TURN_HOST` to the address browsers use to reach it. `./aiuto bootstrap` adds `AIUTO_TURN_PASSWORD` to an existing `.env`.

Before upgrades, store a private PostgreSQL custom-format backup and check its archive index. Test restoration in a separate database. Back up `.env` independently with restricted access. Rebuild with `./aiuto bootstrap`, start the updated containers, and verify service health, schema revision and the test suite. Invoke `./aiuto models` explicitly when the release changes the asset manifest, as the release with the avatar generator does. Tag `aiuto-avatar:local` for rollback as well once it exists.

```sh
(umask 077; docker compose exec -T db pg_dump -U aiuto -Fc aiuto > /path/to/private/aiuto.dump)
```

Keep the restrictive `umask` inside the subshell. A `git pull` in a shell with `umask 077` writes owner-only files, and the image build copies them that way, so the containers cannot read them.

`./aiuto stop` stops containers and preserves the database volume. Keep database archives, credentials, inference assets and temporary runtime artifacts outside version control.
