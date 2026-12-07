# Deploy a selected library with existing audio

For a versioned transfer containing both server code and selected content, use
the [curated export register and handoff workflow](curated-exports.md). It also
records small transfer tests and the pending Mac acceptance checks.

Packs → **Deploy selected content on another machine** combines selected packs,
categories, and collections. Selections are a union, and each lecture appears
once. Preview reports complete, partial, and missing audio before creating a
ZIP. A bundle includes current transcripts, source records, supported companions,
listening routes filtered to the selected lectures, and published recordings.
It never calls TTS. Partially generated but unpublished job caches remain local.
Listener data, preparation jobs, TTS configuration, and voice reference files are
excluded. Use a full library backup if you also want personal state.

The CLI supports repeatable `--pack`, `--collection`, `--category`, `--tag`, and
`--lecture` selectors, or a reusable JSON selection. Parent tags include their
narrower paths. Two example selections are included:

```bash
python -m ailectures --library library-data bundle --repository . \
  --selection tools/deployments/children.json --preview
python -m ailectures --library library-data bundle --repository . \
  --selection tools/deployments/children.json --output /path/to/children-library.zip

python -m ailectures --library library-data bundle --repository . \
  --selection tools/deployments/spider-literature-history.json \
  --output /path/to/spider-literature-history.zip
```

The [curated Mac selection and preparation guide](../tools/deployments/README.md)
adds a narrower family library with broad classics, science fiction, fan essays,
children's stories and selected American history. `prepare --selection FILE`
uses the same selectors; `--skip-complete` keeps already prepared lectures and
`--saved-profile ID` selects an immutable saved rendering recipe. Use
`bundle --require-complete` when every selected lecture must have complete
published audio before writing the archive. Ordinary bundles still support
partial or source-only collections.

On the other machine, install the standalone Python reader and restore into a
**new** library directory. A GPU, TTS server, Manim, and the authored checkout are
not required for playback. Installing from the reader subdirectory avoids the
optional production stack:

```bash
python -m pip install /path/to/ai-lectures/ailectures
python -m ailectures --library /srv/children-library restore children-library.zip
python -m ailectures --library /srv/children-library serve --installed-only \
  --playback-only --host 0.0.0.0
```

`--installed-only` prevents automatic checkout discovery even if you launch from
an `ai-lectures` checkout. Omitting `--host` keeps the server on localhost. The
restore command never overlays an existing library. Existing lecture IDs,
recording IDs and audio bytes are preserved; immutable URLs are resolved against
the new library root. Source media and companion checksums are verified while
building the bundle. Optional prerequisites outside the selected content are
not automatically added.

# Clean up stale audio

Packs → Library storage → **Preview stale audio cleanup** shows the current scan
stage, elapsed time, and counts when a stage has a known total. The finished
preview shows eligible paths and bytes with a command to apply the plan. To
preview from the CLI, run

```bash
python -m ailectures --library library-data gc --repository .
```

Defaults keep the current and previous distinct spoken-text revision and give
candidate files a 30-day grace period. Progress and editorial feedback protect
their referenced historical audio. Source packs and recordings matching retained
text stay intact, including multiple voices/formats. Removed or unknown lectures
are conservatively retained. Only known stale media releases, their production
export copies, stale job caches, and speech-cache directories used exclusively
by stale terminal jobs are eligible. Shared speech caches that also contain
current or unfinished work remain intact; old individual pages within those
mixed directories are not collected.

To keep only the current speech revision, use `--keep-text-versions 1`. To change
the grace period, use `--keep-days N`. These settings must match when applying.
Metadata-only changes do not make audio stale: comparison uses the spoken-text
hash, not description, tag, or source revision changes.

After finishing or cancelling pending generation, stop the reader and any
export/preparation commands, review the preview, and explicitly apply its plan:

```bash
python -m ailectures --library library-data gc --repository . --apply PLAN_ID
```

A changed preview is rejected. Active readers/exports and queued/running jobs
block deletion. No automatic cleanup runs on startup or while generating audio.
For an installed-only server, use `gc --installed-only` instead of `--repository`.
Cleanup receipts remain in `state/gc-receipts/`. Moves and catalog changes use a
transaction marker: after an interruption, `gc-recover` restores uncommitted
moves or finishes committed deletion, without overwriting existing files:

```bash
python -m ailectures --library library-data gc-recover
```

Keep an independent backup before intentionally deleting history. This tool does
not sweep arbitrary legacy `audio-cache/`, private voice stores, or unrecognized
folders.

Staging directories (`.publish-*`, `.install-*`, `.import-*` and similar) are
removed by their owner on success or failure. Only a crash leaves one behind; the
stale-audio preview lists those older than the retention period as
`abandoned-staging`.

## Duplicate published media and leftover publication staging

New publications stage in a hidden directory, move it into the pack store and
hard-link blocks unchanged since the previous release, so each block's bytes are
stored once per workspace. Libraries published before this change hold a full
copy of every earlier block in each release, plus a leftover staging copy of each
release in `exports/audio-<pack>-<uuid>/`. `reclaim` recovers that space within
one library root (run it separately for the custom workspace's root):

```bash
python -m ailectures --library library-data reclaim            # read-only preview
python -m ailectures --library library-data reclaim --apply PLAN_ID
python -m ailectures --library library-data reclaim --recover  # after an interruption
```

The preview hashes every distinct release file and compares it with the checksum
its release declares (expect it to read every published byte once), then saves
`state/reclaim-plans/PLAN_ID.json`. It plans:

- hard links replacing byte-identical copies of verified immutable release files
  under `packs/`. Paths, manifests, checksums, release and recording IDs and media
  URLs are unchanged;
- removal of publication staging whose release is installed with exactly the same
  declared files, all verified.

It retains, and lists, staging whose release never activated (it may be the only
copy of unpublished audio), hand-made bundles and export tickets in `exports/`,
and any file whose bytes do not match its declared checksum (reported as a
finding, never linked or repaired). Speech caches in `build-cache/` and files in
other workspaces are not touched. Applying requires the reader and
export/preparation commands to be stopped; it rechecks each file's identity,
skips anything changed since the preview, records progress in
`state/reclaim-receipts/` and can be rerun. It refreshes the affected releases'
validation fingerprints, so the next startup does not rehash them. `storage`
reports `unique_bytes` (allocated once per file) beside the logical per-release
and per-area sizes. Copy hard-linked libraries with a tool that preserves hard
links (for example `rsync -H`) or the copy will be larger, though still correct.

# Ogg Opus for new recordings

New audio generated through the web UI defaults to **Ogg Opus**, with no command,
environment variable, or extra API argument. The upstream TTS server can keep
returning WAV; the reader encodes Opus at 64 kbit/s VBR. No TTS-server restart is
needed. The reader server must load the updated code. Already queued jobs retain
their original MP3 recipe and remain resumable; existing recordings are retained.

Storage format participates in page cache and request identity, so Ogg and MP3
never reuse mislabeled bytes. The narrator selector labels Ogg profiles, and
both in-progress and published Ogg audio use `audio/ogg`. Existing MP3 files
remain playable; pressing Play does not force regeneration. An explicit profile
setting `output_format = "mp3"`
can opt out; `DKVIS_AUDIO_OUTPUT_FORMAT` remains an explicit override. Direct
Breeze API calls and the shared slide/video TTS tools retain their own transport
and output settings.

# Section-title delivery

The reader preserves Markdown headings **inside the spoken region** as speech
roles. It synthesizes those titles separately, with a quarter-second pause before
and a half-second pause after, then joins the speech as PCM and encodes the page
once. Body text retains its normal narration policy. This does not add spoken
words, change pagination, or turn arbitrary short prose into a title. Headings
outside the spoken region stay unspoken. Cached title pages have their own
versioned delivery identity; ordinary body pages keep their normal request keys.

For Breeze TTS 2, titles use its short-request instruction support. Paragraph
narration remains on the plain-clone long-form policy, which rejects custom
instructions. The title instruction asks for measured, self-contained heading
delivery and is sent as a separate field, never prepended to the words being
spoken. Servers without declared instruction support still receive isolated
titles and pauses. Other providers can declare the supported field in their
existing profile, for example:

```toml
[profiles.YOUR_EXISTING_PROFILE]
title_instruction_field = "instructions"
title_instruction = "Read this as a clearly distinguished section title. Speak only the supplied words."
title_pause_before_seconds = 0.25
title_pause_after_seconds = 0.5
```

Supported fields are `instruction`, `instructions`, `voice_direction`, and
`direction`. Use `title_instruction_field = "none"` to disable title prompts;
isolation and pauses remain. The reader does not guess instruction support for
unknown providers. Pauses are adjustable from zero to five seconds. These are
delivery settings, independent of editorial preferences in
`LECTURE_STYLE_RULES.md`.

# Playback over slower connections

The browser prefetches the next two prepared blocks while the current block is
playing and retains the current prefetched block until it is no longer needed.
Transitions use the downloaded bytes rather than starting a fresh VPN request.
If the next download is still pending, playback waits for it instead of issuing
a duplicate download or replaying the previous block. Old object URLs are
revoked on advancement or narrator changes. Failed or oversized prefetches fall
back to normal playback; buffering retains the saved position.

This is a bounded in-memory buffer, not an offline download or a guarantee of
sample-perfect gapless playback on every browser/car audio system. Generation
lookahead remains a separate, explicit control and prefetching never starts TTS.
