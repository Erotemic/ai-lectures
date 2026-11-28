# Agent instructions for `ai-lectures`

The repository is an extensible AI-authored lecture library. The current
mathematical material originated in a Davis--Kahan research project, but future
curricula need not be about operator theory. Prioritize rigorous, standalone,
listener-paced narration, supporting mathematics, and relevant reading notes
when editing `content/g2/`. Preserve the existing working media
production tools; broader reorganizations are outside a lecture-content pass.


The visualizations are reusable Manim/VTK scenes composed into several decks.
Shared slide/transcript/TTS/video production lives in `dkvis/presentation/`.
Learning scenes and models belong in `dkvis/learning/<topic>/`; authored lecture
text lives in numbered `lectures/` folders. `lectures/index.yaml` owns stable
lecture IDs, prerequisites and course membership; `python -m dkvis.lectures`
previews NetworkX topological ordering, and `--apply` organizes folders.
Use `lecture_path(ID)` in deck manifests rather than hard-coding numbered paths.
Ordering keys must not become Python package names or deck identities. Read
`dkvis/learning/README.md` for the module contract and current catalog.
`DeckSpec.narration` selects an authored transcript. Do not add topic names,
scene-name prefixes, or transcript paths to the shared production tools.
Keep legacy scene files where they are until a conceptual migration is useful.
Preserve presentation content and ordering during organization-only work.

This checkout keeps narrated lectures and their scene/model dependencies.
Unnarrated Davis–Kahan reference decks, including `kitware-talk`, `comprehensive`,
`study`, and `novelty-tour`, and standalone demos are maintained in the `dk`
repository. Do not restore them here as regression surfaces. Preserve the
narrated lecture sequences and shared slide/transcript/TTS/video production.
For substantial slide work, read `briefs/slide-authoring.md`,
`dkvis/components/README.md`, and the relevant retained lecture brief.

Render and inspect slides before claiming a visual improvement. Use draft
quality while iterating. Every scene's final build must contain the complete
intended static content because the handout generator captures final builds.

Presentation-specific `*` / `**` depth belongs in the deck manifest.  Existing
class-level `depth` attributes are compatibility fallbacks and should disappear
as scenes are migrated.

The checked numerical models and their tests are evidence-bearing code.  Do not
change them to make a picture prettier.  If a new visualization needs a new
specialization, implement and test it in the model layer first.

Prefer small conceptual migrations over a mechanical rename of the whole tree.
For future visual work, use short incremental passes:

1. list and render the affected scenes at draft quality;
2. inspect them for clipping, unreadable math, duplicated material and color drift;
3. improve the affected narrated scenes or reusable components;
4. render again before claiming a visual improvement;
5. rebuild the affected lecture and its standalone HTML when ready.

Do not write brittle tests asserting text labels, slide captions, or paragraphs.
Tests should cover numerical model behavior, deck integrity, and actual helper
behavior. Inspect rendered outputs for visual correctness.

## Canonical sine-theta notation

Do not reintroduce `U`/`V` as aliases for the ranges of the sine-theta frames.
The core exposition names the objects the theorem operates on directly:

- `Ahat`: operator under study in the general theorem; Lean/source names this `A`;
- `E0, A0`: trial frame and trial-coordinate operator;
- `F0`: exact wanted frame; `F1, Lambda1`: exact unwanted frame/block;
- `R = Ahat E0 - E0 A0`;
- `Theta0(E0,F0)` / `sinTheta0(E0,F0)`: angles/error between their ranges;
- `delta`: certified spectral separation, not a generic eigengap.

In perturbation slides only, keep `A` permanently equal to the original operator
and write `Ahat = A + H`.  Choose the trial pair from original `A`, so
`A E0 = E0 A0`, `R = H E0`, and `||R|| <= ||H||`.  Use `g` for an original
eigengap of `A`; never silently identify it with `delta`.  `U,V` may still be
used when they are genuinely the notation of another statement, such as
Proposition 4.4.

## Lecture authoring

Read the [project vision and history plan](docs/planning/lecture-project-vision-and-history.md)
when planning lecture coverage. The north star is understanding the full
Davis–Kahan paper, the repository's extensions, and their prerequisites. Use
Lean to progressively validate the learning map; do not block obvious useful
lecture drafts on a complete formal dependency tree. Keep teaching prerequisites,
proof dependencies, and historical influence distinct.

Before writing or revising a lecture, read
[LECTURE_STYLE_RULES.md](LECTURE_STYLE_RULES.md). It records the user's directly
expressed teaching and narration preferences. Keep those rules there rather than
copying or extending them in multiple instruction files. Technical mechanics
belong in [the authoring guide](dkvis/learning/README.md) and
[the implementation notes](briefs/slide-authoring.md).

## Metadata, references, and discovery (including stories)

New stories and lectures are not complete when only the narration has been
written. Maintain the manuscript, its `track.json` entry, the per-lecture
`metadata/<ID>.json` sidecar, and the pack-local `metadata/sources.json`
together. Read the [content pack guide](docs/content-packs.md#author-an-independent-source-pack)
and its [discovery metadata instructions](docs/content-packs.md#subjects-topic-tags-and-learning-paths)
before authoring. Follow the existing pack's schema and conventions rather
than inventing new fields or changing stable IDs.

### Metadata for every new or substantially revised item

- Write a specific, accurate title and short `description` that tell a reader
  what actually happens or is taught. For a story, describe the episode's
  situation and central event, not a generic moral, learning claim, or teaser.
  Keep duplicated title, synopsis/description, and other manifest/sidecar
  fields consistent with the finished manuscript.
- Supply meaningful topical `tags` and coarse-to-fine `tag_paths` for the
  actual subjects, mechanisms, themes, and concepts the work develops. Reuse
  existing human-readable labels where appropriate. Do not merely copy section
  headings, story-form identifiers, or incidental names into topic tags. Use
  specific tags as well as useful broad paths; broad tags alone are insufficient.
- Record source-supported `creators` of works discussed, `places`, `periods`,
  and `chronology` where applicable. Distinguish real history, publication,
  composition, fictional setting, and attribution uncertainty. Do not invent
  dates or map imaginary places into real geography. Original fiction's
  authorship and model provenance are separate from creators of cited works.
- For episodic stories, read the pack's world bible, atlas, parent guide,
  and preceding episodes as applicable. Maintain audience/age information,
  series/season/episode order, continuity, and fiction status using the pack's
  established fields. Update existing routes or sections when needed; don't
  add every specialist item to a starter route. Preserve intentional short
  children's episodes. Do not claim an educational or therapeutic benefit
  merely because a story was written for children.

### References and Wikipedia links are expected

- Add useful, relevant reading references for substantive real-world topics,
  even when they are embedded in fictional adventures or plot retellings.
  Use primary texts/editions, authoritative technical documentation, research,
  and reliable scholarship for factual claims. For retellings or adaptations,
  identify the actual work and edition/adaptation used; distinguish its plot
  from historical or scientific claims and your own interpretation.
- **Include direct Wikipedia article links** for central real-world concepts,
  people, places, works, organisms, machines, or events with appropriate articles.
  These are convenient further-reading entry points, not replacements for
  stronger claim evidence. E.g. a story about an excavator should offer a
  relevant excavator article as well as appropriate equipment documentation.
  Link the specific article, not a search result, generic homepage, or unrelated
  disambiguation page. Do not force links for incidental mentions, invented
  characters, or wholly imaginary settings. There is no reference-count quota.
- Keep links and bibliographic notes outside the spoken region. Register
  useful Wikipedia and other reading links in `metadata/sources.json` under
  stable pack-local source IDs, with title, publisher/author when known, URL,
  and an honest scope note; link them from the sidecar's `related_resources`
  using `source_id` and a specific `reason`. Reuse existing source records.
  Include relevant links in the non-spoken further-reading/companion section
  as appropriate so manuscript readers can find them too. Do not use a new
  `wiki_links` field that the reader does not consume.
- Check the actual article and source, including relevance, canonical URL or
  redirect, and claim support. Never invent article titles, URLs, quotations,
  publication details, or source-check status. If network access is absent,
  reuse suitable established records and explicitly report remaining unverified
  candidates or evidence gaps; do not describe guessed links as verified.
  The existing [wiki review workflow](reviews/README.md#bulk-wiki-pre-pass)
  and `tools/verify_wiki_candidates.py` support later verification of registered
  wiki findings; article existence alone does not establish factual accuracy.
- Use the pack's evidence fields (e.g. `historical_claims` or story
  `rationale_citations`) for substantive claims, with accurate text anchors,
  resolvable `source_ids`, locators when useful, and explicit evidence scope.
  Distinguish sourced physical facts, textual facts, original fictional events,
  and editorial applications of caregiver guidance. An invented plot does not
  need a citation for every event; a source on reading practices does not
  demonstrate learning, developmental, or sleep outcomes from our story.

### Author's final check

Read the complete finished narration and compare the metadata and references
against it before delivery. Verify one valid spoken marker pair, stable IDs,
manifest membership/order, matching sidecar paths, extracted word counts,
source-ID resolution (including nested evidence), and appropriate route and
series continuity. `python tools/sync_spoken_metadata.py --tracks PACK`
previews count corrections; add `--write` for the assigned pack if needed.
Use focused checks and report any unresolved issues; do not gate playback on
incomplete editorial diagnostics or run unrelated builds for routine content.
A manuscript-to-metadata check is not independent source verification. When
explicitly recording audit receipts in an authorized audit pass, use
`tools/description_audit.py record` with the actual reviewer, scope, depth, and
final revision; do not label a spot check as a full review. Independent
pack-only handoffs must not edit the shared audit registries; report the
review performed and outstanding gaps in the handoff instead.

## Lecture model provenance

Maintain the lecture's `provenance.yaml` when changing content, following the
[model attribution instructions](dkvis/learning/README.md#model-attribution).
They specify the separate slide/transcript revision records, runtime model
identity, and generation-time snapshots. Include the cover when attribution
changes so its visible model credit is refreshed; see the
[partial-update instructions](README.md#updating-one-scene).

## External illustrations

Use images with on-slide attribution. Commit selection/access logic and source
records, not downloaded images. Keep images and their license/provenance
snapshots in the portable ignored asset store, as described in
[the asset guide](docs/EXTERNAL_ASSETS.md). Reuse the attributed-image component
for portraits. Retain original creator credit separately from lecture/model
authorship; do not silently substitute another image if access fails.

## Private voice material

Private reference identifiers, recordings, reference transcripts, and personal
experiment outputs must remain in ignored local storage and out of committed
examples or documentation. Use only approved reference names in shared
examples. Raw voice recordings remain untracked even when their basenames
are approved for documentation.

## Independent content pack handoffs

Content authoring can continue independently of the library refactor. Read
[the handoff guide](docs/agent-content-handoff.md) when preparing or integrating
agent source snapshots. Each content agent should own an explicit pack directory;
keep its manuscripts, metadata, source records, and examples together. Existing
source paths remain supported; new packs can use `content/<namespace>/`.

When resuming an existing strand after the listening-route reorganization, read
[the continuation instructions](docs/agent-content-handoff.md#resume-after-the-listening-route-reorganization).
The interrupted expanded Journey to the West has a pack-local handoff linked
there. Preserve its existing namespace and playback IDs when continuing.

Ordinary ZIPs of assigned pack directories are supported. Use
`tools/content_overlay.py apply` for recoverable imports and conflict protection;
snapshot receipts and hash-aware packaging are optional conveniences handled by
the tools. Plain ZIP replacements require an explicitly exclusive pack scope.
Content-only updates must not modify shared server code, global registries, or
machine state. Keep editorial diagnostics separate from delivery: an unindexed
manuscript or incomplete citation must not disable usable lectures. Do not run
repository-wide tests, TTS, or builds for routine content imports; use focused
checks when changing the relevant tooling.
Runtime pack files are exporter outputs, not an authoring contract that agents
need to hand-maintain. The specialized World History merge rules below continue
to apply to concurrent additions within that shared track.

## Concurrent World History lecture work

The World History audio track accepts contributions from multiple agents.
Stable lecture IDs are public playback/cache identifiers. Reserve and verify
new IDs against the *current* repository before starting a series. The
`200000`–`299000` range belongs to the independent *How We Know* archaeology
strand; literary series must use another free range.

Do not install a stale overlay with `unzip -o` over the repository. It can
replace `content/world-history/track.json`,
`metadata/sources.json`, shared tests, or the README and discard work by
other agents. Instead apply lecture overlays with
`python tools/merge_world_history_overlay.py --zip /path/to/overlay.zip`.
That tool merges catalog additions by ID and refuses differing existing files.
Contributions should contain new transcript and per-lecture metadata files,
unique per-series documentation, and proposed shared JSON catalogs. Avoid
rewriting common tests and README files for routine lecture additions. Run the
world-history reader tests after integrating and verify the full inventory.

## Commit attribution

Always commit your completed changes before handing off. Keep unrelated work in
the shared checkout out of those commits.

Every agent-authored commit must carry a `Co-authored-by:` trailer naming the exact model (and weights/config variant, when known) that produced it, per its own runtime identification — never copied from earlier commits; if undeterminable, say so.

<!-- BEGIN llm_resource_tally v0.3.0 (managed block — regenerated by `install`; edits below will be overwritten) -->
## LLM resource accounting
A git post-commit hook — and Claude Code hooks when wired — records the measured token and model
usage this repository costs. It is automatic bookkeeping and is not part of whatever task you were
given.

- Rows and mutable rollups are written under `.llm_resource_tally/local/`, which is gitignored.
  Recording therefore never modifies a tracked file and never blocks a commit, merge, rebase, or
  stash.
- Never hand-edit, hand-count, revert, or clean up ledger rows, and never let accounting block the
  repository work you were asked to do. Recording is best-effort by design.
- Treat totals as coverage of observed, allocated work rather than proof of complete history.
  Cross-repo/submodule duplicate guards are local to this user and machine, and
  `python3 .llm_resource_tally/tool doctor` can identify common gaps but cannot prove historical
  completeness.
- **Publish before you hand off substantial work.** Run
  `python3 .llm_resource_tally/tool publish`: it snapshots local rows onto the append-only ledger
  at `.llm_resource_tally/ledger/` and refreshes lifetime totals at
  `.llm_resource_tally/lifetime-totals.json`. Stage and commit what it writes in whichever
  repository owns those paths, preferably as its own commit so accounting stays out of unrelated
  diffs. This is routine — nobody should have to remember to ask you for it, and unpublished rows
  exist only on this machine.
- If accounting itself looks unhealthy, run `python3 .llm_resource_tally/tool doctor` — it checks
  hook wiring, backends, transcript retention, and ledger health, and names what to fix. Otherwise
  continue the repository task normally.
- After a fresh clone, run `python3 .llm_resource_tally/tool install` once to arm git-local hooks.
  It is offline and idempotent, and it reads the committed `.llm_resource_tally/settings.json`
  policy.
<!-- END llm_resource_tally -->
