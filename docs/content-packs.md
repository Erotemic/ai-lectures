# Portable content packs and the audio library

The library now has one server for source browsing, prepared audio, and optional
remote TTS. Start it from the repository with `make serve`, then open `/`.
Old `/audio` bookmarks redirect into the library. Original presentations are at
`/presentations`, including preserved `/?deck=...` bookmarks.

The implementation is in `ailectures/`. All active audio source packs live in `content/<namespace>/`. The older
`draft-stages/tts-*` directories have been migrated; incoming older ZIPs remain
supported through path relocation. Each source pack owns its `track.json`, manuscripts,
metadata, reading sources, and declarative examples. No shared Python registry,
global lecture list, or navigation edit is required.

## Browse collections

Each indexed lecture or story appears in one Library collection. That home
collection determines what plays next. Search and subject guides link to the
same lecture and collection pages. **Content packs** lists the installable
bundles and provides inventory, import, and export controls.

The catalog API's `courses` array contains the public collections, and each
lecture's `collection_id` identifies its home. Older collection bookmarks
open the corresponding home collection or a list of collections for a former
cross-pack route. Both `/collections/...` and `/courses/...` links are accepted.

Library starts with broad category cards. Mathematics contains its individual
collections; Children's Stories groups standalone stories and episodic series.
Optional audience filters and category choices are remembered for the selected
listener on each device. They are browsing preferences: all content stays
accessible. Source files, lecture IDs, existing audio and listening progress do
not change when browsing organization changes.

A pack can declare its own grouping in `track.json`, for example:

```json
{
  "categories": ["Stories", "Imagination"],
  "audiences": ["children", "families"],
  "age_range_label": "Ages 3–4"
}
```

These are optional fields alongside the existing ID, title and lecture list.
Singular `category` and `audience` fields are also supported. A collection may
belong to multiple categories. Names are pack-local labels and need no central
registration. Existing tracks receive compatibility categories; an unclassified
new pack remains visible under Other collections. Unindexed manuscripts keep
their categories without being inserted into an ordered collection.

Episodic packs can also supply `series_title` and `sequence_recommended: true`.
The reader uses the series name and an episode-order cue on its card. Collection
cards show a compact description; the complete summary remains on the collection
page under About this collection.

This is a browsing structure that can evolve while independent authoring
continues. It does not require moving manuscripts or changing pack ownership.

### Subjects, topic tags, and learning paths

**Mathematics** opens a subject guide with families of related collections.
The guide lives in [`content/mathematics-guide/`](../content/mathematics-guide/).
Each collection offers **Plan a learning order** to open Study plan, which
uses explicit prerequisite evidence and the listener's background.

Subject families can expand independently, and **Jump to a subject** opens the
chosen family directly. Expansion choices are remembered for the selected
listener on the device.

Topic tags describe subject matter independently of order. Click a tag on a
lecture or collection to find related material across subjects. **Tag** in
Browsing options selects a whole topic; the ordinary keyword search also
searches tags, descriptions, outlines, and work creator names. Tag filters are bookmarkable with `?tag=Spectral+theory` and can
combine with category, audience, and audio filters. Lecture pages show a compact tag preview and expandable broader/narrower paths. Topic searches in Study plan and Learning map can find these concepts
without treating a shared tag as a prerequisite or mathematical claim.

Tags can be authored on `track.json`, its individual lecture entries, and
per-lecture metadata. The lecture inherits the track's broad tags plus its own
entry and metadata tags. Use a small, consistent vocabulary of human-readable
subjects and concepts, for example `Linear algebra`, `Spectral theory`, or
`Conditional expectation`. A broad pack spanning several subjects should use a
broad inherited label and put narrower concepts on the relevant entries.
Optional navigation collections may also have tags. Tags travel in runtime
exports; they change descriptive revisions but preserve speech identity.

#### Coarse-to-fine tag paths

Use `tag_paths` for explicit broader-to-narrower relationships, on the track,
lecture entry, or per-lecture metadata. Each path is an array of whole labels:

```json
{
  "tags": ["DNA"],
  "tag_paths": [
    ["Science", "Biology", "Molecular biology", "DNA"],
    ["Place: Europe", "Place: France", "Place: Paris"]
  ]
}
```

Tag filters match a label anywhere in a lecture's paths. Thus `Biology` finds
lectures specifically tagged `DNA`, while a broad `Biology` association never
creates an unrecorded `DNA` association. Multiple paths can describe overlapping
subjects or regions. Labels remain ordinary strings: `/` and `>` inside a flat
tag do not create hidden hierarchy. No central registration is needed for an
authored path. Keep paths short (at most eight distinct labels, at most 64 paths
per source field); malformed optional paths are ignored. Existing flat tags
continue to work.

The reader supplies curated broader paths for common existing topic/place
labels. Unknown or ambiguous places remain flat; ancient names are not mapped
to modern countries. Regions describe associations rather than nationality or
coverage of every contained place. Prefer the most specific justified authored
label; do not scatter incidental names from the manuscript into geography.

Numeric chronology yields separate paths for each date meaning: BCE/CE,
millennium, century, and decade where the range is narrow enough. A single
authored year remains a leaf, including its approximate qualifier. Wide ranges
stay broad and do not generate a tag for every intervening year. Publication
(`work`), story setting (`setting`, also accepting the older `fictional_setting`
spelling), composition (`composition`), covered period, historical environment
(`context`), lifetime, and textual witness remain distinct. Do not manufacture dates for timeless scientific topics.

Stats shows geographic paths at continent scale first. Americas contains
North America and South America, with Central America under North America.
Known parent associations also extend older authored paths that begin at a
narrower region. Broad labels never acquire unrecorded child coverage.
Cross-continental regions and water bodies remain separate browsing branches.
An ambiguous place such as Cambridge can have a pack-local path when the
lecture identifies which Cambridge; the global label remains ambiguous.

**Stats → Coverage from broad to specific** shows expandable dimensions and
unique lecture counts. Selecting any branch opens All lectures filtered by that
tag; the Tag field and keyword search also recognize broader path labels.
Counts overlap across paths and should not be added as disjoint coverage.

A source-owned directory can declare `guide_for` on a hub to offer its directory
on the corresponding category page. Its optional `browse_sections` groups
collection links without changing their parents or lecture membership:

```json
{
  "id": "start",
  "title": "Choose a subject",
  "role": "hub",
  "lectures": [],
  "guide_for": ["Mathematics"],
  "browse_sections": [
    {
      "title": "Foundations",
      "summary": "Choose the background you need.",
      "collections": ["my-route", "linear-algebra:main"]
    }
  ]
}
```

Unqualified references are local to the owning pack. Cross-pack references may
be installed later and appear as **Not installed** until available. Directory
links are shown separately as organization links in Learning map; they never
become teaching dependencies. The category's **Browse every collection and
lecture**, search, and direct URLs retain access to the full inventory. Directory
sections and category-guide declarations belong to the declaring collection and
are not inherited by its children.

### Descriptions, work creators, places, and periods

Lecture sidecars can supply compact discovery metadata without changing speech:

```json
{
  "description": "Follows the prince’s investigation and revenge, examining staged evidence, surveillance, political authority, and the competing textual witnesses.",
  "creators": [{"name": "William Shakespeare", "role": "author"}],
  "places": ["Denmark"],
  "periods": ["Early modern"],
  "tags": ["Drama", "Literary criticism"]
}
```

`creators` credits the **work discussed**, separately from lecture/model
provenance. Roles are `author`, `attributed_author`, `compiler`, `translator`,
`storyteller`, `oral_tradition`, and `anonymous`. Add a `note` when attribution,
collaboration, translation, or a received continuation needs qualification.
Do not turn a traditional attribution into a certain historical author, credit
an editor as the work’s author, or invent an individual author for oral material.

`places` records named associations with the content, including relevant
origins and settings. It does not assign a modern nationality, translate an
ancient place into today’s borders, or assert that every episode occurs there.
Use the manuscript’s geographical scope; avoid adding every incidental place
mentioned. `periods` holds named associations such as `Early modern` or
`Victorian era`, without inventing numerical bounds. Both fields can also be
supplied on individual `track.json` entries. Neither inherits from broad tracks.

The reader derives clickable `Place:`, `Period:`, and `Author:` tags. Valid
`chronology` records also produce qualified date and century tags, keeping
`Work date`, `Historical period`, `Story setting`, `Lifetime`, and
`Surviving witness` separate. BCE has no year zero. Very broad ranges remain
explicit ranges instead of generating thousands of misleading century tags.
Reference publication years, lecture IDs, and casual date mentions do not
supply chronology. Optional malformed metadata never blocks playback.

Use a short, specific `description` to state what the lecture covers, what it
explains or argues, and the scope of a multipart installment. A title repeated
as a sentence is insufficient. The reader also exposes a compact `outline`
from narrated headings, excluding production appendices. When no description
is authored, existing stated aims, themes, or scope provide a preview; otherwise
an outline preview is explicitly identified by `description_basis: "outline"`.
Outline fallback previews are not represented as editorial summaries of prose.

`/api/library/catalog` supplies descriptions, outlines, creators, place/period
associations, searchable tags, and date coverage **without transcripts**. LLMs
can inspect this catalog before deciding which full lectures to retrieve. For
one known item, `/api/library/lectures/NAMESPACE:ID?summary=1` returns the compact
metadata without source text, transcript, or recording page bodies.
The same fields survive pack export/install and appear in the learning map.

Stats at `/stats` shows place, named-period, date-axis, author, and tag coverage,
including missing place metadata. Counts use unique lectures; overlapping places,
periods, dates, and routes should not be added together. Missing metadata does
not establish that the content lacks the corresponding subject or location.

`python tools/enrich_discovery_metadata.py --report /tmp/discovery.json` previews
the curated metadata backfill; `--apply` appends missing fields under the shared
source lock. Existing descriptions and creator records win. The rule file at
`tools/data/discovery-rules.json` records the work identities and source-based
associations. Reviewed `geography_overrides` pair specific lecture IDs with
places and an exact manuscript anchor; stale anchors fail the authoring proposal
rather than silently reusing an outdated interpretation. Existing place records
are retained. Repeated `--lecture NAMESPACE:ID` options limit preview or apply to
selected lectures, for example:

```bash
python tools/enrich_discovery_metadata.py --lecture world-history:045000 --report /tmp/selected-geography.json
```

Changes affect sidecars, never narration, IDs, or route order.
Authoring new content should supply these fields directly rather than relying
on the bounded backfill rules. Factual or attribution corrections still require
source review; matching text is not independent verification.

### Dates and chronological browsing

Library offers oldest/newest sorting under **Sort results**.
Each collection's contents also have **Order this collection**, with the authored
order as the default. A chronological view can be bookmarked with, for example,
`?order=date-work` or `?order=date-period-desc`. Dates sort by starting year,
then ending year. Equal ranges retain the original order, including story and
analysis parts of the same work. Undated items stay last in either direction.
Overlapping or approximate ranges do not establish an exact sequence.

**Listen in displayed order** adds the visible chronological sequence to the
selected listener's queue and starts it. Search filters apply to that sequence.
Automatic continuation follows the queue when enabled. The collection's ordinary
playback controls continue to use its authored order. Date browsing does not
rewrite tracks, lecture IDs, manuscripts, or recordings.

Optional lecture metadata can carry separate date axes:

```json
{
  "chronology": {
    "work": {
      "start": -500,
      "end": -300,
      "approximate": true,
      "label": "c. 500–300 BCE",
      "basis": "composition",
      "note": "Illustrative schema example; an authored range needs source support.",
      "source_ids": ["local-reading-record"]
    }
  }
}
```

| Axis | What its dates describe |
| --- | --- |
| `work` | Composition or publication of the work; specify which in `basis` |
| `period` | Historical or geological period covered by the lecture |
| `setting` | Time in which a story is set |
| `context` | Historical environment of a nonfictional subject, distinct from a story setting |
| `composition` | Composition of a work, when recorded separately from its publication |
| `life` | Lifespan of the subject |
| `witness` | A surviving manuscript, edition, or other textual witness |

Use signed integer years: negative for BCE, positive for CE, with no year zero.
`end` defaults to `start`; `start` must not exceed `end`. `approximate` defaults
to false. `label`, `basis`, `note`, and pack-local `source_ids` are optional.
Labels and notes can explain uncertain composition, serialization, multiple
publication dates, or rounded geological ages without implying calendar
precision. A date for a surviving edition does not establish when the original
work was composed. Do not substitute editorial timestamps, modern translations,
or an arbitrary date mentioned in the lecture for a subject date. Leave an axis
absent when evidence does not support it. Invalid optional records are omitted
without disabling the lecture.

Story-setting sort uses only `setting`, never a fallback to `work`, `context`,
or a manuscript date. A traditional heroic frame can use an approximate sorting
anchor with `basis: "legendary_setting"` and an explicit note that it does not
establish historicity or date every embedded episode. Do not assign invented
years to creation myths or calendars that cannot be related to BCE/CE. Place
and named-period tags can still describe such material without numeric dates.

All lectures shows coverage for the selected date axis and offers dated/undated
filters. Stats links to both groups. To audit the indexed authoring tracks:

```bash
python tools/audit_chronology.py --output /tmp/chronology-coverage.json
```

The JSON report lists every indexed lecture, its metadata path, available axes,
and absent axes, grouped by pack. An absent axis can be unknown or inapplicable;
it does not mean that the lecture's content is recent. This source audit does
not count unindexed manuscripts or separately installed runtime packs; Stats
reports the actual live catalog.

A collection in `track.json` or `navigation.json` may declare the same
`chronology` object. Otherwise, the reader derives an axis only when every member
has a valid date on that axis. Identical work dates and bases preserve that work
date; other complete groups show **Range of dated contents**. Partially dated
collections remain undated on that axis, rather than presenting a partial range
as complete coverage. Pack-local metadata travels in runtime exports and works
on a standalone server. These descriptive dates are separate from teaching
prerequisites, proof dependencies, and historical influence.

### Main routes and deep dives

Use `track.json` to set the public listening order. The reader uses the
`namespace:main` collection ID and can take its order and chapters from the
default sequence in `navigation.json` when that sequence covers every
indexed item in the pack exactly once. For a new ordering, update the
manifest directly or supply a complete local default sequence.

Existing `navigation.json` files can describe surveys, focused reading orders,
and cross-pack paths for editorial use and portable release records. The reader
links old route bookmarks to the relevant home collections.

```json
{
  "default_collection": "survey",
  "collections": [
    {
      "id": "survey",
      "title": "My Subject · Guided Survey",
      "role": "main",
      "chapters": [
        {
          "title": "A first topic",
          "lectures": ["001000", "003000"],
          "collection": "first-topic"
        }
      ],
      "related_collections": ["another-pack:survey"]
    },
    {
      "id": "first-topic",
      "title": "A First Topic · Extended Study",
      "role": "deep_dive",
      "parent": "survey",
      "lectures": ["001000", "002000", "003000"]
    }
  ]
}
```

Use either an ordered `lectures` list or `chapters`; chapter order flattens into
the playback order. A chapter's optional `collection` links its extended study.
Within a chapter, use either `lectures` or an ordered `sessions` list. Each
session has its own `title` and `lectures` list; the reader displays its estimated
listening time and keeps the containing route's playback order. Session grouping
does not split manuscripts, change recording identities, or impose duration
requirements. Complete existing recordings are the smallest units of grouping.
Local references use the pack namespace; qualified references can point across
packs. Exported packs carry the expanded navigation records. A standalone
reader applies the same home-collection rule.

Collection roles are `main`, `deep_dive`, or `hub`. A `hub` may have no lectures
and simply introduce child routes. `parent` must identify a collection in the
same pack; parents cannot cycle. Related links may cross packs. Collections
inherit categories, audiences, and background, with optional `categories`,
`audiences`, and `assumed_background` overrides. A hub with `guide_for` and
`browse_sections` can serve as a subject directory linking to home collections.

`preparation_collections` supplies optional links to background courses. These
are learner suggestions, not formal proof dependencies or access gates.

An ongoing strand can use `include_sections` instead of `lectures`, for example
`"include_sections": ["my-expanded-retelling"]`. This selects entries from the
owning pack's current `track.json` in its declared order. The same option works
on individual chapters. New entries in that section join the route automatically;
the writer does not maintain a second list of episode IDs. Keep shorter surveys
explicitly curated so an expanding deep dive does not lengthen the main route.
Exported packs store the resulting ordered members for independent playback.

Navigation updates reload with source discovery. Invalid navigation retains the
previous usable routes, or the original collection on first discovery, and
reports a diagnostic without disabling manuscripts. Newly indexed lectures
join their home collection. Ordering edits reuse the lecture IDs and audio.

The current editorial choices and remaining overview work are recorded in
[the reorganization notes](planning/listening-routes-reorganization.md).
`python tools/audit_listening_routes.py --output /tmp/listening-routes.json`
reports the complete audio inventory, route coverage, cross-pack references,
and estimated listening time. It does not run synthesis or media builds. An
unavailable optional pack is reported separately from a broken reference to a
pack that is present.

## Start the server

```bash
make serve
# Equivalent, with an explicit LAN bind:
python -m ailectures serve --repository . --host 0.0.0.0
```

`--library` is a global option before the command. Its default is `library-data/`,
which is ignored by Git. Keep this directory: installed media and listener state
are durable. `build-cache/` inside it can be regenerated; `packs/` and `state/`
should be backed up. The original `audio-cache/` remains intact.

There is no server mode to switch. Installed audio plays without a backend
request. Production loads TTS settings lazily, probes configured connections,
and uses the existing generation queue and audio checks. An outage affects
preparation, not browsing or prepared playback. Backend recovery requires no
server restart. Generation needs the source checkout's production modules and
FFmpeg/ffprobe; prepared playback needs neither executable nor inference hardware.

Optional connection overrides retain the original names:

```bash
python -m ailectures serve --repository . --tts-config /path/to/tts.toml
make serve AUDIO_TTS_PROFILE=kokoro AUDIO_TTS_ENDPOINT=http://127.0.0.1:8880/v1/audio/speech
```

An explicit TTS config is a complete configuration, following the existing TTS
loader. Without that override, a source checkout uses the shared configuration
and its ignored machine-local overlay. Private endpoints and reference material
remain local. No browser can choose an arbitrary TTS endpoint.

## Storage and backups

Packs shows lecture/audio coverage and narration counts. Its storage section
separates active releases, retained history, personal state, build caches, exported
copies, and unregistered pack files. Accounting runs on request and does not
synthesize audio or validate lecture content.

```bash
python -m ailectures --library /path/to/library storage
python -m ailectures --library /path/to/library backup /path/to/library-backup.zip
python -m ailectures --library /path/to/new-library restore /path/to/library-backup.zip
```

A library backup includes installed releases and durable state: listener profiles,
progress, queues, feedback, catalog history, and preparation requests. SQLite
snapshots include committed database data while the server runs. Restore uses a
new or empty directory and supports a different machine/path. Immutable recording
URLs retain their identity. Missing retained files are reported in the backup
receipt; available data still backs up.

Authored files in the repository remain a separate backup concern. Preserve them
with Git or the source ZIP workflow; export their packs when moving to a reader
without the checkout. Unregistered/staged candidates and duplicate `exports/`
are not included in a library backup. Keep those separately when needed.
Published blocks unchanged between releases of one lecture's audio are hard links
to the same file; see [reclaiming duplicate media](deploying-selected-library.md#duplicate-published-media-and-leftover-publication-staging).

Removing a pack disables discovery and retains media required by old playback,
feedback, and history. Automatic media deletion stays disabled. Explicit stale-audio previews and offline collection,
selected-content deployment bundles, and audio format/buffering options are documented
in [the deployment and audio guide](deploying-selected-library.md).
`build-cache/` can be cleared with the server and preparation workers stopped;
completed recordings in installed packs remain available. Clearing build work can
require unfinished preparations to synthesize their missing pages again. The old
repository `audio-cache/` is preserved and is not part of this cleanup policy.

## Author an independent source pack

Use a namespace that does not conflict with an existing pack. Numeric local IDs
may repeat in other namespaces. The stable identity is the pair, such as
`music-theory:001000`; ordering belongs to the course manifest.

```text
content/my-subject/
  track.json
  001000-introduction.md
  metadata/001000.json
  metadata/sources.json
  examples/...
```

A minimal `track.json`:

```json
{
  "id": "my-subject",
  "title": "My Subject",
  "summary": "What this collection teaches.",
  "lectures": [
    {"id": "001000", "file": "001000-introduction.md", "section": "foundations"}
  ]
}
```

The Markdown uses the existing single `BEGIN SPOKEN LECTURE` / `END SPOKEN
LECTURE` HTML-comment pair. The shared extractor is now `ailectures.core.extract_text`;
the original script remains a compatible command. Reading references in sidecars
should resolve in the pack's `metadata/sources.json`; missing reading records
produce diagnostics while usable lectures remain available. Legacy G2/G3
source-catalog fallbacks are resolved into explicit records at export time.

For source handoffs, agents can return ordinary ZIPs of their assigned directory;
see the [handoff guide](agent-content-handoff.md). The source importer retains
conflicting originals and makes updates recoverable. Source discovery retains
usable snapshots across restarts while individual files are being fixed.
Agents changing the same source pack still need a deliberate merge. Existing
World History contributions continue to use `tools/merge_world_history_overlay.py`.
Use the immutable releases below when transferring prepared playback packs.

### Optional companion files

An individual lecture's metadata can declare pack-local files. No companion is
required to author, import, listen to, or generate narration:

```json
{
  "companions": [
    {
      "id": "interval-score",
      "title": "Interval score",
      "path": "companions/interval-score.pdf",
      "role": "prepared",
      "attribution": "Creator and license credit"
    }
  ]
}
```

Use `role: "source"` for editable sources (including declarative score JSON), or
`"prepared"` for a rendered score, image, audio example, or other downloadable
file. Companion IDs are unique within a lecture. Paths are relative to the pack;
hidden paths, parent traversal, and symlinks are excluded. Attribution is kept
with the file's record and displayed beside its reader link. Optional `recipe`
records how a prepared file was produced; `input_spoken_sha256` binds it to an
exact transcript and lets the reader label an older realization.

Declared files are copied into exports and served by the standalone reader.
The reader discovers additions and edits without restarting; missing companions
produce diagnostics without removing usable narration. Source file links check
their digest: reopen the lecture after changing a file to get its new link.
Installed releases retain their original files for historical access. Changing
companions changes the lecture's content revision, while unchanged speech keeps
its identity and existing recordings. Synchronized playback and independent
companion-only add-ons remain later extensions.

## Export and transfer

Export an existing track, including matching installed recordings:

```bash
python -m ailectures export --repository . --pack music-theory \
  --output /path/to/transfer/music-theory \
  --zip /path/to/transfer/music-theory.zip
```

Use `--source-only` to omit media. To import recordings from the original cache,
select the exact configuration used to generate them:

```bash
python -m ailectures export --repository . --pack g2 \
  --audio-profile kokoro --variant narrator-a-v1 \
  --output /path/to/transfer/operators
```

Only complete current recordings are imported by that legacy-cache command unless
`--allow-partial` is specified. An existing file alone is insufficient: its
request identity must match the current text, profile, pagination, and settings.
The importer measures durations and preserves available segment timings. Unknown
historical settings are not reconstructed from filenames or modification times.
Imported files are copied; the original cache is not modified.

Installed recordings, including deliberately partial recordings, are included
by a normal export and enumerate their exact coverage. Every recording carries
the full transcript pagination used for it. Readiness is recorded per variant;
partial audio must never be presented as a complete lecture.

On another machine:

```bash
python -m ailectures --library /path/to/library install /path/to/transfer/music-theory.zip
python -m ailectures --library /path/to/library serve --host 0.0.0.0
```

For a machine without the source checkout, build the small standalone reader:

```bash
uv build ailectures --out-dir /path/to/transfer
```

Transfer its wheel and install it with pip or uv. It packages the complete web
UI and depends on Starlette/Uvicorn, without NumPy, NetworkX, Manim, VTK, TTS
models, or FFmpeg. Use its `ailectures` command with the same arguments above.
A pack's reading links can still require Internet; all prepared playback and
reader UI assets are local.

## Live discovery and revisions

The server polls for completed releases every two seconds (`--poll-interval`)
and also offers an explicit Refresh action. Filesystem discovery, repository
rescans and catalog composition run in that background loop, not in ordinary
page requests; until its first cycle completes after start-up, requests still
discover what is on disk. Publications committed through the pack store (by
this server, another server process or the CLI) are visible to the next request,
because every read checks the committed selections; a dropped-in release
directory or an edited manuscript appears within one poll interval, or at once
with Refresh. Multiple server processes share SQLite activation state. No
content change requires restarting the server. Changing server or renderer code
still does.

Repository discovery checks file signatures and reuses parsed pack snapshots in
ignored `.content-state/` storage, including after a restart. Editing a pack
rebuilds that pack's snapshot; changes to the parsing code invalidate cached
parses. A new installation or parser update needs one initial scan. Companions,
reading records, and navigation updates remain discoverable without a restart.

For unattended discovery, copy `library.example.toml` to a machine-local file:

```toml
pack_roots = ["/path/to/inbox"]
excluded = []

[pins]
```

```bash
python -m ailectures serve --config /path/to/library.toml
```

An inbox accepts `pack.json` directly, one directory below it, or two directories
below it. Copy into an outside or hidden staging directory, validate the release,
and rename the completed directory into the inbox. Archives are installed
explicitly through the CLI or Packs screen; partially copied archives are not
automatically extracted. Discovery never installs a half-written release.

Each immutable release has a digest and, for updates, a `parent` release:

```bash
python -m ailectures export --repository . --pack music-theory \
  --parent PREVIOUS_RELEASE_SHA256 --output /path/to/new-release
python -m ailectures install /path/to/new-release
```

An update is accepted only against its expected active base. Concurrent additions
of different packs both survive. Concurrent revisions of one base produce a
conflict, leaving the losing candidate staged. An explicit operator selection
can use `install --expected CURRENT_RELEASE_SHA256` to select a different release;
producers should use the correct parent instead of overriding conflicts.
Identical imports are idempotent. Dependency and identity conflicts roll back
activation, and old media remains available to active players and feedback.

`[pins]` can map a pack ID to an exact available release digest. `excluded` skips
discovery for listed packs. These are optional local policies; ordinary additions
need no configuration edits. Selection-policy changes in the config file are
read at startup; pack additions and revisions under its configured roots are live.
The operator CLI command `remove PACK_ID` disables a pack immediately and retains
its data; explicit installation re-enables it. Automatic discovery respects
that removal. The web interface has no pack removal control. Removal never
deletes data, and removed official packs are not cleanup candidates (see
[cleanup](deploying-selected-library.md#clean-up-stale-audio)). A publication
interrupted mid-activation is never activated later by discovery (see
[interrupted publications](deploying-selected-library.md#interrupted-publications)).

SQLite is the activation authority. `library.lock.json` is a generated diagnostic
snapshot, never an authored registry or an input supplied by a content producer.
A source checkout gives current authored text priority over installed text and
attaches only recordings with matching spoken content. A standalone installation
uses its selected source releases. Retained media for older speech remains
historical. Multiple media-only speech revisions without a selected source are
reported as ambiguous instead of choosing one by scan order.

Source edits, spoken edits, and media regeneration have separate identities.
A bibliography-only revision can reuse unchanged speech. Edited speech cannot
inherit an older recording as if it spoke the new words. Active players keep
their chosen revision and immutable media URLs while the library refreshes.

## Server and voice settings

Open **Settings** to choose the server’s default TTS profile and each profile’s
voice default and quick-select voices. Turn off **Automatic quick select** to
choose the shortlist explicitly; **More voices** keeps the complete catalog.
Active generation and the selected voice remain accessible. Voice catalogs can
be refreshed, and voice IDs can be registered with a display name. Prepared-only
servers can manage voices from their installed recordings without a TTS connection.

These shared preferences persist in local server state and travel in library
backups, not content-pack exports. Existing device voice choices take precedence;
**Use server default on this device** applies the shared default to future
lecture selections without interrupting playback. **Playback on this device**
saves continuous playback and blocks-ahead choices immediately. Their defaults
are on and two blocks ahead; saved choices remain in effect.

Settings also exposes playback-only serving. Turning it on stops pending
library generation and hides generation/cache-clearing controls. A playback-only
flag supplied at startup remains authoritative and cannot be disabled through
the page. TTS connections, models, and audio formats remain in the server’s TTS
configuration; Settings displays the configured model and output format.

## Playback-only serving

For a machine serving existing recordings without an inference service:

```bash
make serve PLAYBACK_ONLY=1
# Or, with the standalone reader:
python -m ailectures serve --playback-only
```

Alternatively set `playback_only = true` at the top level of `library.toml`
and pass `--config /path/to/library.toml`. This hides generation and cache-clearing
controls, rejects their API calls, disables the legacy production mount, and
leaves queued generation jobs idle after a restart. Existing recordings, voice
selection, listening progress and feedback stay available. The mode is explicit;
a temporary TTS outage on a production server does not change its configuration.

## Prepare audio

Lecture pages have one **Voice for playback and generation** selector. Voices
with audio appear first; the shortlist also includes active preparations, one
default per configured TTS profile, and the current selection. **More voices**
opens the searchable full catalog, including other Kokoro voices. **Use this voice**
changes the same playback/generation selection without starting synthesis.
Each choice shows its generated-block count. **Play** generates only the selected
block if needed and plays it. Continuous playback defaults to on with two
blocks ahead; saved device preferences take precedence. Selecting another voice
keeps the same block and starts it from the beginning, making comparisons easy.
It never substitutes a different narrator. Check **Continue to next blocks** to
advance automatically. **Blocks ahead** sets the number of upcoming blocks to
queue: 0 generates each next block when playback reaches it; 2 queues the current
block plus up to two following blocks. This preference is remembered on the device.
**Cache whole lecture** prepares the selected voice without starting playback;
**Stop generation** cancels unfinished work and retains completed blocks.
**Clear this voice’s cache**, under **Audio blocks & generation**, retires the
selected profile/voice’s recordings for this lecture at all generation speeds
and forces fresh speech requests the next time you press Play or cache it.
Stop active generation for that voice first. Other lectures and voices remain
available. Old immutable recording URLs continue working for historical playback;
the physical media and superseded scratch caches remain for offline garbage
collection. This action does not immediately reclaim disk space.
Play leaves an already queued whole-lecture preparation running; stop that
preparation first if you want subsequent requests to generate individual blocks.
Generation speed is under **Speech settings**. Collection pages
can queue a whole collection, and Production can explicitly queue the whole library.
The listening queue is labelled separately from the generation queue.

The lecture’s playback button and persistent footer share Play, Pause, Resume,
and pending-playback cancellation state. Browsing collections or another lecture
keeps the current recording playing; press Play on the new lecture to switch.
**Return to lecture** opens the playing transcript at its current position.
The footer shows a clickable next title for previewing the next lecture;
**Next** starts it; **Previous** plays the preceding item, including one just
consumed from the listening queue. **Return to lecture** is disabled when the
playing lecture is already open. These controls follow the active listening queue or playing track,
including when you browse elsewhere.

The Production page retains configured TTS profiles, remembered voice choices,
service voice discovery, voice-ID registration, and speech generation speed.
The top-level `profile` in `tts.local.toml` selects this machine's audio default
(for example, `profile = "kokoro"`). It takes precedence over the general
`DKVIS_TTS_PROFILE` used by rendering tools. An explicit `--audio-tts-profile`
or `DKVIS_AUDIO_TTS_PROFILE` remains an audio-specific override. Explicit browser
voice choices are remembered; new selections otherwise use the configured default.
Existing `audio-cache/registered-voices.json` entries are imported additively;
new registrations live in durable `state/voices.sqlite3` and are shared with the
compatibility reader. Raw reference material stays on the TTS host. Previously
discovered voice catalogs remain available during outages; refresh them explicitly
when the service recovers.

Each preparation shows ready/missing/queued/rendering blocks, its narrator,
queue position, passage progress and available ETA. Cancel controls stop unfinished
work for that lecture preparation and retain completed blocks. Lecture pages also
show block coverage for the selected voice before any audio has been generated.
**Generation for this lecture** lists active work for every voice, even after
switching playback to another narrator, with a stop control for each preparation.
Production job titles link to their content pages. Each preparation has one
cancellation button, which shows **Stopping…**
while the request is pending. Cancellation is recorded before worker cleanup;
slow media probing and copying happen outside the final activation transaction.
A cancelled preparation cannot subsequently publish its staged recording. Speech
already running on a backend without cancellation support may finish remotely;
its cancelled output is discarded locally.
Completed blocks can play from the local build cache during preparation; exact
recording snapshots keep listening positions and feedback attached to those bytes.
Completed block requests publish portable partial recordings. Additional blocks
share the same voice queue and preserve previously published audio; preparing the
whole lecture reuses cached blocks. These controls do not
require opening JSON diagnostics.
Older imports whose label exactly identifies a configured profile can also fill
missing blocks when their pagination matches. Existing audio stays unchanged;
the new recording retains the original recording's identity and recipe in its
inheritance metadata. Other speakers are never inferred from a display-name match.

The same preparation workflow is available without keeping a browser open:

```bash
python -m ailectures prepare --repository . \
  --lecture music-theory:001000 --profile kokoro
python -m ailectures prepare --repository . \
  --course music-theory:main --profile kokoro
```

Completed recordings publish as media packs and appear in the library. Different
narrators are retained independently. Explicitly requested preparations are stored
in `state/production.sqlite3`, including their source revision and synthesis
configuration. Course batches enqueue their full selection before processing.
The Production page lists these server-owned requests across browsers and provides
cancellation and retry controls.

**Generate all audio** is available alongside the whole library, categories,
collections, sections, sessions, packs, and filtered lecture lists. Its preview
shows complete, partial, and unrecorded lectures for the selected voice profile
before you queue anything. **Count audio in any voice** counts a complete
recording in any profile as covered. Playback-only servers show overall
coverage.

Queued and running preparations appear first, followed by requests needing
attention. Completed and cancelled requests remain in collapsed finished history,
ordered by their latest update. History shows compact narrator/date summaries in
pages of 20; expand an entry for block details or to retry a cancelled request.
Unchanged background polls preserve the current view and open details. Repeating
an identical preparation reuses its existing job and matching audio.

Pending work resumes automatically after a restart. Worker leases bound concurrent
preparations across processes; within one server process, all preparations and
both workspaces share a per-backend synthesis limit
([parallel generation](voice-profiles.md#parallel-generation)). Selected-block requests have one reserved slot
alongside background whole-lecture work. Completed request-addressed pages in
`build-cache/speech/` are reused. Changing one passage can reuse unchanged pages;
a bibliography-only edit reuses all unchanged speech. Backend failures use bounded
retries; cancellation survives restarts. A changed voice/backend configuration
blocks the old request with an explicit status rather than generating different
speech under the old recipe. Start a new preparation to use the revised settings.
No TTS request runs during ordinary catalog loading or prepared playback; only
previously requested preparations are resumed in the background.

## Personal learning plans

**Study plan** at `/learning-plan` supports three choices: reach a lecture,
follow a collection from a selected starting lecture, or find material whose
recorded prerequisites are satisfied by your background. Links from collections,
lectures and the learning map preselect the relevant destination. Starting later
does not imply knowing everything earlier: prerequisite closure adds back any
required preparation that has not been marked familiar.

Only required teaching links constrain the default order. A selected collection
supplies tie-breaking preferences; its adjacency is not turned into a mathematical
prerequisite. Proof dependencies and suggested links have separate opt-in controls.
Historical influence, adaptations, relatedness and collection membership never
become prerequisite claims. The plan lists missing required material and actual
dependency cycles, with blocked dependants, instead of dropping constraints.
It can display usable preparation without claiming a complete valid plan.

Familiarity choices are **Need to learn**, **Think I know / review**, and
**Confident I know**. Uncertain material remains in the plan by default. An
explicit option to assume it records that assumption visibly. A confident choice
cuts the prerequisite search at that lecture: it represents background supplied
by the learner, not evidence that the library taught or assessed it. Playback
completion never changes familiarity. Optional readiness prompts help users
reconsider their confidence without pretending to administer a graded assessment.

Familiarity binds to the complete authored manuscript, including its written
companion. A content change makes a confident choice uncertain until reconfirmed;
metadata-only changes do not. Old component IDs never imply mastery of a whole
combined lecture, even when the former part's ID survives consolidation.
Unmapped or obsolete choices remain visible for review and clearing.

Anonymous background choices persist locally. Named-listener choices live in the
listener database and travel with history exports and backups. Individual updates
merge independently, stable update IDs make retries idempotent, and explicit
Unknown choices are retained. New choices use server arrival order; transfer
merges timestamps and stable IDs. This is deliberate user state, not formal proof
certification or automatic cross-server synchronization. A named listener can
explicitly copy device background where it has no existing choices.

**Listen in this order** appends the constructed sequence to the existing queue
and starts its first step. **Add this order to my listening queue** appends without
starting. Retries on the same displayed result reuse queue entry IDs. Presentations
remain explicit steps to open; missing audio is not implicitly generated.

### Pack-local teaching notes

Optional per-lecture metadata can supply a `learning` record:

```json
{
  "learning": {
    "reviewed": true,
    "prerequisites": [
      {
        "lecture_id": "linear-algebra:001000",
        "reason": "Uses bases, kernels and composition of linear maps."
      }
    ],
    "recommended": [],
    "background": ["Elementary algebra and solving linear equations."],
    "readiness_checks": [
      "Can you find a basis of a matrix kernel and explain what its dimension means?"
    ]
  }
}
```

Use current qualified lecture IDs and explain the actual mathematical use. Mark
reviewed preparation only after inspecting the lesson; an empty required list
can be correct for a self-contained introduction. Distinguish required knowledge
from optional review and from a requirement to watch a particular recording.
Record unmapped assumed skills as prose rather than inventing prerequisite
lectures. These are teaching judgments, not Lean dependency exports.

The initial notes cover 21 proof, linear-algebra, multivariable-calculus and
introductory-analysis lectures, alongside the existing operator-course links.
Other lessons can still be planned, but absent review metadata is shown as a
coverage gap, never proof that no background is needed. Optional malformed notes
do not hide a usable lecture. Notes already travel as ordinary metadata; authors
need no runtime-pack edits, shared registry change or mandatory import check.
Keep learning-map provenance separate from narration and slide authorship.

## Listeners and feedback

The persistent player shows the lecture's collection and what comes next.
**Next** and **Automatically play the next lecture** follow the collection order
or the active personal queue. The automatic-continuation choice is remembered
per device. Playback stops at the end of the collection or queue.
Automatic transitions use prepared audio; missing speech requires a deliberate
play/generation action. A completed or repeated queue occurrence starts again
from the beginning rather than resuming its final block.

Phones use a compact Menu and player with touch-sized controls, safe-area
padding and height-aware page spacing. The player's **More** controls retain
native audio/volume controls and speed. **Audio blocks &
generation** on a lecture retains voice preparation, passage selection,
continuation/lookahead, cancellation and speech speed. Complete prepared
recordings play through their passages by default; an explicit single-block
preference is preserved. Unprepared speech keeps generation continuation opt-in.

Access is immediate. Use **This device** for browser-local progress, or add/select
a named listener to share progress through this server. A device remembers the
choice. Another device selects the same listener without a password or login.
Entering an existing name selects that listener, including differences in case
or incidental whitespace. Duplicate-profile repairs retain device aliases,
listening progress, and queues so devices can continue using the original identity.
The Listening page exports/imports personal history and can copy device-local
history into a named listener where no shared position already exists. Its
editable listening queue is device-local for anonymous use and shared through
the server for named listeners. Add a lecture from its lecture page, reorder or
remove entries in Listening, and choose Play on a queue item to start there.
Automatic continuation consumes completed queue entries; unavailable lectures
remain listed. Queue actions apply to the current list so independent additions
from different devices survive. Listener-history exports include the queue.

Progress is saved locally before network work and queued for replay. Updates use
optimistic record versions and stable event IDs. Deliberate rewinds are valid;
a late checkpoint from another device cannot overwrite a newer position. The
UI retains conflicting local progress and offers an explicit choice. Completion
can be changed in Listening. Resume across narrators uses an approximate text
anchor when exact timing cannot be reused. Sentence seeking and highlighting use
measured speech-chunk boundaries where available and interpolate within each
chunk. Recordings without usable timing metadata use an estimated position;
optional timing problems never prevent playback.

Listening offers **Import old reader history** when this browser has the old
`/audio` page selections. Existing positions are left alone and original browser
keys are retained. The old reader did not record timestamps, completion, or source
and recording revisions; those identities remain unknown in imported history.
Lecture pages offer an explicit approximate resume or a restart. Available old
layout/settings records remain with personal history, separate from content packs.
Merely loading an audio file does not overwrite a saved listening position.

References are available from Library and Packs, and each lecture has an
**Open references page** link. The page supports search, course selection and a
plain-text view. It retains reading reasons, complete source records and their
lecture context, including sources cited only in nested evidence claims. Historical
lecture links retain their original reading records. Original presentation reading
companions remain available through Presentations; syllabus reading records also
appear in the new references view.

Feedback stays bound to the exact content revision and recording the listener
had open, even after an update. The form retains drafts across navigation and
validation errors, and captures the playback context when drafting begins rather
than moving it as playback continues. Submissions preserve a transcript snapshot. Editorial status
is appended separately; a new release never automatically closes old feedback.
Open **Packs → Review feedback** to search comments, inspect their submitted
transcripts, and compare changed passages with the current lecture. Status changes
retain an append-only history and an optional editorial note. Explicitly select
“Record the current lecture revision as addressed” when a fix is verified; the
status API records that revision as `addressed_revision`. Imported feedback keeps
its submitted transcript readable even when the original pack is absent.

Feedback transfers separately from content and listener history:

```bash
python -m ailectures feedback-export /path/to/feedback.json
python -m ailectures feedback-import /path/to/reviewed-feedback.json
```

The Packs screen provides the same export/import. Feedback events carry no
listener identity. Import merges by stable IDs, is idempotent, and rolls back
on conflicting existing payloads. It does not replace local feedback with a
remote machine's snapshot.

## Pack schema and checks

Schema version 1 is validated by `ailectures.packs.load_release`:

- `pack.json` declares the pack ID, `source` or `media` kind, parent, namespaces,
  exact required releases, and release digest.
- `catalog.json` contains lecture/course records and typed relationships.
  Lecture revisions cover source, metadata, and explicit referenced source
  records; spoken text has its own SHA-256. Original presentation identities use
  stable deck names with legacy graph aliases.
- Recording records contain a variant, recipe digest, canonical speech pages,
  ordered segment paths, checksums, measured durations, media types, optional
  measured/interpolated timing records, and an explicit completeness flag.
- `checksums.json` indexes every payload file. The release digest hashes the
  canonical manifest without its own digest, together with that checksum index.
  Escaping paths, links, unsupported schemas, and damaged declared payloads
  are rejected. Unindexed side notes are ignored. Installation stages and
  validates declared payloads before activation.

Optional companion sources and prepared files now transfer with packs and appear
as reader downloads. New renderers and synchronized music/visual playback can
build on those records later. Existing validated score JSON and source notes are
preserved in source exports. This pass does not alter mathematical models,
rendered deck composition, or existing presentation scene order.

Run the portable contract tests and existing reader regression checks:

```bash
python -m pytest -q tests/test_content_packs.py
python tools/lecture_inventory.py
node tests/test_audio_reader_progress.js
```

## Review metadata coverage with a smaller model

**Metadata review**, also linked from Stats, shows evidence-bound proposals and
structural review cues. Assign a pi/Qwen agent the
[metadata review handoff](metadata-audit-agent.md). It can work through bounded
request files without loading every lecture at once. Export and validated import
commands are under `python -m ailectures metadata-audit`; an optional explicit
OpenAI-compatible runner is also available. Browsing does not call a model.

Review caches include the lecture's speech and descriptive metadata, prompt
contract, reviewer job label and chunk boundaries. Partial/invalid responses
remain incomplete; a valid empty result records a completed model pass without
claiming exhaustive coverage. Supporting quotations are verified against their
excerpt, incidental associations and existing metadata are suppressed, and
stale proposals cannot be approved. Approval/dismissal are local diagnostic
choices; approved proposals are downloadable for a separate authoring pass.
They do not edit lectures, invalidate audio, or alter the factual-review registry.

**Topic graph** is an alternative content browser. Choose a collection and a
dimension (topics, places, authors, or a date axis), search for a lecture or label,
and follow coarse-to-fine connections. Click a topic or lecture node to explore
its neighborhood; use the lecture links in the connection list to open content.
The canvas limits visible neighbors and offers pan, zoom and node dragging;
connection lists expose additional results without hiding them behind the graph
limit. Counts are distinct lecture counts within the selected scope. Connections
are descriptive associations, not teaching/proof prerequisites; Learning map
retains those separately. Internal navigation preserves current playback.

To check whether archived source deliveries actually reached a checkout:

```bash
python tools/audit_content_imports.py untracked/apply-issues untracked/apply-issues2 \
  --output /tmp/content-import-audit.json
```

This reads ZIPs without applying them and reports matching, changed or missing
manuscripts, occupied IDs, missing catalog entries and source-record differences.
Byte equality and subject overlap are different questions; conflicting old IDs
must never overwrite a newer lecture just to make an archive apply cleanly.
