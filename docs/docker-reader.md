# Run the reader with Docker Compose

The Docker service runs the playback-only reader with one server process.
Both workflows publish port 18701 on the host's loopback address by default.
Build on the Pi to select its platform from the official Python base image.
[Docker official Python image](https://hub.docker.com/_/python).

## From a curated export

Unzip an export containing `compose.yaml` and run the following from the
extracted directory.

```bash
docker compose up --build -d
docker compose logs -f reader
```

Open `http://localhost:18701` on the Docker host once the startup log reports
the listener. At first start the service checks `content.zip` against the
export manifest and restores it into its named volume. The image is built
from the bundled wheels. The build needs the Python base image in the local
cache or access to its registry.

If your Docker installation lacks Buildx and supports the classic builder,
use `DOCKER_BUILDKIT=0 docker compose up --build -d`.

Leave `content.zip` beside `compose.yaml` for the read-only mount. Recreating
the service reuses the restored catalog, illustrations, and listening state.
`docker compose down` stops the service and keeps the volume. Use a distinct
project name with `docker compose -p NAME up --build -d` for a different
export, which gives it a separate library volume.

## From the checkout

Run from the repository root with an existing installed or restored library.
The service defaults to `./library-data` and the checkout's accepted artwork.

```bash
docker compose up --build -d
```

Set `AILECTURES_LIBRARY` to use a different library directory and
`AILECTURES_VISUALS` to override the artwork directory. The library is mounted
read-write for listening state. Set `AILECTURES_UID=$(id -u)` and
`AILECTURES_GID=$(id -g)` when the owner of the library differs from the
default `1000:1000`. The checkout build installs its reader dependencies from
the package index.

Set `AILECTURES_PORT` to run a second reader alongside an existing host
service. Set `AILECTURES_BIND` to publish on a specific host address. A
Tailscale Serve proxy on the Docker host can use the default loopback
listener. [Tailscale Serve documentation](https://tailscale.com/docs/reference/tailscale-cli/serve).

## Run directly on the host

Curated exports still include the offline Python wheels and direct restore
and launch commands. Use the host workflow for live authoring and TTS
production. [Curated export guide](curated-exports.md).
