# Custom reader workspace

Use the **Custom reader** tab to paste plain text, optionally title it, select a
saved voice profile, and save it or start listening. A reading is saved before
rendering begins. Existing block preparation, lookahead, publication, transcript
navigation, sentence seeking, resume, and voice selection remain the authority.
Plain text is literal, not a Markdown manuscript: normalize line endings and
trim outer whitespace, but do not remove markup or interpret lecture markers.
The request limit is 2 MiB of UTF-8 text per reading.

## Storage and authority

A custom reader is a second **library workspace**, not a collection/category in
the official catalog. By default `--library /data/library` creates
`/data/library-custom-reader` as its separate durable root. Configure another
location with `serve --custom-reader-root /data/readings` or the top-level
`custom_reader_root` key in the server TOML. Both roots must be disjoint, and
both need writable persistent volumes when deploying in containers. If the
default root would land on a container's ephemeral image layer, the server does
not enable the custom workspace and reports why in its health report; mount a
volume and set the root explicitly (see the commented example in `compose.yaml`).
An explicitly configured root on that layer is used, with a health warning.

Each workspace has its own `packs/`, `state/` (catalog, snapshots, jobs, listener
state), `build-cache/`, and `exports/`. The custom workspace does not discover
repository tracks, external packs or loose files. Only voice configuration is
shared: server preferences, saved voice recipes and registered voice metadata
remain in official `state/`, with no custom transcript or recording payload.
The two production managers have independent durable job queues and job
leases, but share one in-process synthesis limit per speech backend (see
[voice profiles](voice-profiles.md#parallel-generation)). In-process playback and
API URLs are scoped by workspace; the browser uses a separate storage prefix.
Switching workspaces reloads the page rather than leaving an official player
attached to custom endpoints. Inside a workspace the normal persistent player
continues across readings. Named listener profiles/progress are separate.

`/custom-reader/` serves the same reader module graph; its mounted API serves
only its own catalog, media, jobs and listeners. No draft content appears in the
official catalog, search, statistics, deployment or pack exports. The tab is not
shown on servers launched in playback-only mode. Changing the shared playback-
only preference cancels generation in both workspaces.

## History, export and discard

Each saved reading is an immutable single-lecture source pack with its own
namespace. The active source-pack selection is the history index: no separate
transcript or draft index is maintained. Generated media uses the existing
immutable media release publisher; custom audio releases require their exact
source pack selection. Published coverage and active job counts are displayed
separately, using the same audio-status predicates as official recordings.

**Export pack** downloads the source and whatever audio is already published,
including partial recordings if present. This is a portable, self-contained
pack; it does not install it in the official library. Import or curate that
export explicitly if you want to promote it. There is no automatic promotion.
Use the ordinary pack backup command with the custom root to back up its
separate history; official backups do not include the custom root. An export
includes no job/cache or listener state.

**Discard** atomically deactivates the source and generated media selections
and cancels outstanding jobs for that reading. Publication cannot reactivate
it because its source dependency is no longer active. Like ordinary pack
retirement, discard is not secure deletion: immutable releases, snapshots,
finished job specifications, caches, and earlier exports can remain on disk.
After discard, new requests for the reading's transcript, published media and
job playback/control return not found. Previously downloaded or browser-cached
bytes cannot be recalled. Explicit exports remain independently downloadable.
To erase the entire custom workspace, stop the server and remove that separate
root (and any independently retained exports/backups); do not remove the official
root. Per-reading secure erasure is not implemented. Discard records the reading
and its time in the custom workspace (marked as such in `state/workspace.json`);
the explicit `gc` preview/apply for the custom root can remove a discarded
reading's releases and caches once the retention period has passed since the
discard (see [cleanup](deploying-selected-library.md#clean-up-stale-audio)).
Restoring an earlier release of the reading withdraws its discard record. A
reading exported and installed in the official library follows official retention.

Each browser keeps the custom workspace's last navigation catalog (reading titles
and audio status, not transcripts) and its recent visits on that device, separate
from the official library's, so the tab opens without waiting for the server; the
next successful load replaces it, including after a discard.

This is a local/server-shared workspace, not an access-controlled private vault.
Anyone allowed to use the reader server can open saved custom readings. When
rendering, text is sent to the configured speech backend. No content is sent to
the speech backend merely by saving it.
