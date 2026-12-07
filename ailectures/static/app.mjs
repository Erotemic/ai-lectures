import { audioAvailability, hasCompleteAudio, sameTranscript } from "./audio-status.mjs";
import { ReactionState, reactionControls, migrateReactions } from "./reactions.mjs";
import { creatorLine } from "./creators.mjs";
import {
  randomId,
  customReader, workspaceURL, pagePath, workspacePrefix,
  api,
  post,
  el,
  getStored,
  store,
  lectureURL,
  clock,
} from "./api.mjs";
import { Player } from "./player.mjs";
import { ProgressSync, mergeSharedProgress } from "./progress.mjs";
import { ListeningQueue } from "./queue.mjs";
import { transcriptBlocks, recordingTranscriptParts, words } from "./transcript.mjs";
import { visualFigure } from "./visuals.mjs";
import { CatalogBrowser, revealAnchor } from "./browse.mjs";
import { collectionReturnPath, lecturePackId } from "./browse-model.mjs";
import { catalogView, sameCatalog, sameContent, mergeCatalog, audioChanges, navigationView, fullView } from "./catalog-view.mjs";
import { compactAudioLabel } from "./all-lecture-views.mjs";
import { readCachedCatalog, saveCachedCatalog } from "./catalog-cache.mjs";
import { openQuickOpen, quickOpenSections, recentVisits, recordVisit } from "./quick-open.mjs";
import { followingLecture, precedingLecture } from "./playback-route.mjs";
import { migrateLearningState } from "./learning-state.mjs";
import { dateAxes, chronologyLine } from "./chronology.mjs";
import { recentListening } from "./listening-history.mjs";
import { topicLinks } from "./topics.mjs";
import { bulkAudioControl, refreshBulkAudioCounts } from "./narration.mjs";
import { expandedSections, restoreSections } from "./section-state.mjs";
import {
  legacyPositions,
  approximateLegacyPosition,
} from "./legacy-progress.mjs";
const $ = (id) => document.getElementById(id);
const routeModules = new Map([
  ["/lectures", () => import("./all-lectures.mjs")],
  ["/word-cloud", () => import("./word-cloud.mjs")],
  ["/stats", () => import("./stats.mjs")],
  ["/feedback", () => import("./feedback.mjs")],
  ["/references", () => import("./references.mjs")],
  ["/learning-map", () => import("./learning-map.mjs")],
  ["/learning-plan", () => import("./learning-plan.mjs")],
  ["/topic-graph", () => import("./topic-graph.mjs")],
  ["/metadata-audit", () => import("./metadata-audit.mjs")],
  ["/settings", () => import("./settings.mjs")],
  ["/production", () => import("./production.mjs")],
]);
let catalog = { lectures: [], courses: [], packs: [] },
  profile = getStored("listener", ""),
  progress = {},
  pendingConflict = null;
let reactions = new ReactionState(profile);
let playingQueueEntry = null;
let renderToken = 0;
let navigationToken = 0;
let lectureAudio = null;
let renderedLectureURL = null;
let lectureIndex = new Map(),
  catalogTag = null;
let navigationCatalog;
let currentCatalogView = navigationView;
const catalogDetails = new Map();
let searchLoad;
const device = getStored("device") || randomId();
store("device", device);
let sequence = getStored("sequence", 0),
  saveChain = Promise.resolve();
const message = (text) => {
  $("message").textContent = text || "";
};
const link = (text, href) =>
  el("a", {
    href: workspaceURL(href),
    ...(["/presentations", "/learning-paths"].some((prefix) =>
      href.startsWith(prefix),
    )
      ? {}
      : { "data-nav": "" }),
    text,
  });
const button = (text, action, primary = false) =>
  el("button", {
    type: "button",
    class: primary ? "primary" : "",
    onclick: () => Promise.resolve(action()).catch((e) => message(e.message)),
    text,
  });
const description = (text) => el("p", { class: "intro", text });
const title = (text) => el("h1", { text });
async function loadPageModule(load, token) {
  try {
    return await load();
  } catch {
    if (token === renderToken) $("main").replaceChildren(
      title("This page didn’t load"),
      el("a", { href: location.href, text: "Reload this page" }),
    );
    return null;
  }
}
const byId = (id) => lectureIndex.get(id);
const ready = row => hasCompleteAudio(row);
const badgeText = row => ({"not-applicable": "Presentation", complete: "Ready to play",
  partial: "Partial audio", stale: "Audio needs an update", missing: "Transcript available"})[audioAvailability(row)];
const badge = (row) => el("span", { class: "badge", "data-audio-badge": row.id, text: badgeText(row) });
// A publication changes only audio facts: update their indicators in place
// at once, then reconcile the active catalog view (filter membership,
// readiness and result counts, graph labels, row handlers) from the catalog
// already in memory. Nothing is refetched; scroll, filters, focus, expanded
// sections and playback are kept. Frequent publications share one re-render.
const catalogPage = path => !(customReader && path === "/") &&
  (["/", "/collections", "/courses", "/lectures", "/listening", "/stats", "/topic-graph"].includes(path) ||
    /^\/(collections|courses)(\/|$)/.test(path));
let audioReconcile = null, lastTyped = 0;
document.addEventListener("input", () => { lastTyped = performance.now(); }, true);
function adoptAudioChanges(ids) {
  updateAudioIndicators(ids);
  if (!ids.length || !catalogPage(pagePath())) return;
  const path = pagePath();
  const reconcile = () => {
    // Filters are kept in the URL, so they survive; wait out active typing.
    if (performance.now() - lastTyped < 1500) { audioReconcile = setTimeout(reconcile, 1500); return; }
    audioReconcile = null;
    if (pagePath() === path) rerenderPreservingState().catch(error => message(error.message));
  };
  audioReconcile ||= setTimeout(reconcile, 1500);
}
function updateAudioIndicators(ids) {
  const main = $("main");
  for (const id of ids) {
    const row = byId(id);
    if (!row) continue;
    for (const node of main.querySelectorAll(`[data-audio-badge="${CSS.escape(id)}"]`)) node.replaceWith(badge(row));
    for (const node of main.querySelectorAll(`[data-audio-label="${CSS.escape(id)}"]`)) node.replaceWith(compactAudioLabel(row));
  }
  refreshBulkAudioCounts(main);
}
const courseLink = (course) => customReader ? workspaceURL("/") : "/collections/" + encodeURIComponent(course.id);
const lectureLink = (id, course = null) => {
  if (byId(id)?.kind === "presentation") return "/presentations?deck=" + encodeURIComponent(byId(id).deck);
  const params = new URLSearchParams();
  const current = new URLSearchParams(location.search);
  const returnTo = collectionReturnPath(current.get("return"), course, location.origin);
  if (course && returnTo && pagePath().startsWith("/lectures/") && course === byId(id)?.collection_id)
    params.set("return", returnTo);
  return lectureURL(id) + (params.size ? "?" + params : "");
};
function recordingLink(id, course, release) {
  const url = new URL(lectureLink(id, course), location.origin);
  url.searchParams.set("release", release);
  return url.pathname + url.search;
}
const contextKey = () => profile || "device";
function persistProgress() {
  store("progress:" + contextKey(), progress);
}
function saveCheckpoint(position) {
  if (!position) return;
  const selectedProfile = profile,
    key = selectedProfile || "device";
  const state = getStored("progress:" + key, {}),
    old = state[position.lecture_id];
  const payload = {
    ...position,
    course_id: position.course_id ?? null,
    completed: position.explicit_completion
      ? position.completed
      : position.completed || old?.completed || false,
    update_id: randomId(),
    device_id: device,
    sequence: ++sequence,
    expected_version: old?.version || 0,
  };
  store("sequence", sequence);
  state[position.lecture_id] = {
    ...payload,
    updated_at: new Date().toISOString(),
    version: (old?.version || 0) + (selectedProfile ? 1 : 0),
  };
  store("progress:" + key, state);
  if (profile === selectedProfile) progress = state;
  if (!selectedProfile) return;
  const queue = getStored("pending:" + selectedProfile, []);
  queue.push(payload);
  store("pending:" + selectedProfile, queue);
  saveChain = saveChain
    .then(() => flushProgress(selectedProfile))
    .catch((e) => message(e.message));
}
const progressSync = new ProgressSync({
  onSaved: (selectedProfile, state) => {
    if (profile === selectedProfile) progress = state;
  },
  onConflict: (conflict) => {
    if (profile !== conflict.profile) return;
    pendingConflict = conflict;
    $("progress-conflict").hidden = false;
  },
  onError: () =>
    message(
      "Progress is saved on this device and will sync when the server is reachable.",
    ),
});
const flushProgress = (selectedProfile = profile) =>
  progressSync.flush(selectedProfile);
$("use-local").onclick = async () => {
  if (!pendingConflict) return;
  const c = pendingConflict;
  const queue = getStored("pending:" + c.profile, []);
  const latest =
    [...queue].reverse().find((p) => p.lecture_id === c.payload.lecture_id) ||
    c.payload;
  const payload = {
    ...latest,
    expected_version: c.current?.version || 0,
    update_id: randomId(),
    sequence: ++sequence,
  };
  store("sequence", sequence);
  progressSync.useLocal(c, payload);
  pendingConflict = null;
  $("progress-conflict").hidden = true;
  await flushProgress(c.profile);
};
$("keep-shared").onclick = async () => {
  if (!pendingConflict) return;
  const c = pendingConflict;
  progressSync.keepShared(c);
  if (profile === c.profile) {
    if (player.row?.id === c.payload.lecture_id) {
      player.ready = false;
      player.open(
        player.row,
        c.current,
        c.current?.recording_id || player.recording?.id,
      );
    }
  }
  pendingConflict = null;
  $("progress-conflict").hidden = true;
  render();
  await flushProgress(c.profile);
};
const player = new Player({
  checkpoint: saveCheckpoint,
  message,
  next: ({ automatic = false } = {}) => {
    if (playingQueueEntry) {
      const id = playingQueueEntry.id;
      return listeningQueue.advance(id, automatic).then(updatePlaybackRoute);
    }
    if (!player.row || customReader) return;
    const { course, next } = followingLecture(catalog.courses, byId(player.row.id)?.collection_id, player.row.id);
    if (!course) return;
    if (next && byId(next)) {
      if (byId(next).kind === "presentation") {
        if (automatic) return message("The next step is a presentation. Choose Next to open it.");
        location.assign(lectureLink(next, course.id));
        return;
      }
      return navigate(lectureLink(next, course.id), automatic ? "prepared" : true);
    } else if (next)
      message("The next lecture in this route is not installed on this server.");
    else message("You’ve reached the end of this route.");
  },
});
const listeningQueue = new ListeningQueue({
  profile: () => profile,
  lectures: () => catalog.lectures,
  message,
  onChange: () => updatePlaybackRoute(),
  play: (entry, automatic = false) => {
    if (byId(entry.lecture_id)?.kind === "presentation") {
      location.assign(lectureLink(entry.lecture_id));
      return;
    }
    playingQueueEntry = entry;
    return navigate(lectureLink(entry.lecture_id, byId(entry.lecture_id)?.collection_id), automatic ? "prepared" : true);
  },
});
async function enqueueEntries(entries, { play = false } = {}) {
  const selectedProfile = profile;
  for (const entry of entries) await listeningQueue.edit({ action: "add", entry }, selectedProfile);
  if (profile !== selectedProfile) return;
  message(`Added ${entries.length} steps to your listening queue.`);
  if (play && entries.length) await listeningQueue.play(entries[0], true);
}
const continuation = $("continue-course");
continuation.checked = getStored("continue-course", true);
continuation.onchange = () => store("continue-course", continuation.checked);
$("previous-lecture").onclick = async () => {
  try {
    if (playingQueueEntry) {
      await listeningQueue.previous(playingQueueEntry.id);
      await updatePlaybackRoute();
      return;
    }
    if (!player.row) return;
    const { course, previous } = precedingLecture(catalog.courses, byId(player.row.id)?.collection_id, player.row.id);
    if (!previous || !byId(previous)) return;
    if (byId(previous).kind === "presentation") location.assign(lectureLink(previous, course.id));
    else await navigate(lectureLink(previous, course.id), true);
  } catch (error) { message(error.message); }
};
$("next-lecture").onclick = () => Promise.resolve(player.next()).catch((error) => message(error.message));
$("skip-back").onclick = () => player.seekBy(-15);
$("skip-forward").onclick = () => player.seekBy(15);
$("jump-to-text").onclick = async () => {
  try {
    if (!player.recording || player.revealCurrentText()) return;
    const row = player.row;
    const current = byId(row.id);
    const href = current && sameTranscript(row, current) ? lectureLink(row.id, player.course)
      : recordingLink(row.id, player.course, row.origin.release);
    // Navigate without changing playback, even if a different profile is now
    // preferred or the currently playing recording is historical.
    await navigate(href, "locate");
    if (player.row?.id === row.id && !player.revealCurrentText()) message("The current spoken text could not be located.");
  } catch (error) { message(error.message); }
};
$("repair-playing-clip").onclick = async () => {
  const row = player.row, recording = player.recording, index = player.index;
  if (!recording || !window.confirm(`Regenerate clip ${index + 1} in ${recording.label || recording.variant}? The existing audio is kept until a valid replacement is published.`)) return;
  try {
    const {repairBlocks} = await import("./audio-repair.mjs");
    await repairBlocks(row, recording, [index]);
    message(`Clip ${index + 1} repair queued. See Production for progress.`);
  } catch (error) { message(error.message); }
};
let playbackRouteToken = 0;
async function updatePlaybackRoute() {
  const token = ++playbackRouteToken;
  const row = player.row;
  if (!row) return;
  const current = byId(row.id);
  const { course, index, next } = followingLecture(catalog.courses, current?.collection_id, row.id);
  const olderText = current && current.spoken_sha256 !== row.spoken_sha256;
  const returnHref = olderText ? recordingLink(row.id, course?.id, row.origin.release)
    : lectureLink(row.id, course?.id);
  $("playing-title").href = returnHref;
  $("playing-title").textContent = olderText ? "Earlier transcript · " + row.title : row.title;
  $("playing-title").title = "Open lecture: " + row.title;
  const returnLink = $("return-to-lecture");
  const viewedRelease = new URLSearchParams(location.search).get("release");
  const alreadyHere = location.pathname === new URL(returnHref, location.origin).pathname
    && (!viewedRelease || viewedRelease === row.origin.release)
    && lectureAudio?.row.revision === row.revision;
  returnLink.hidden = alreadyHere;
  returnLink.href = returnHref;
  const track = $("playing-track");
  track.hidden = !course;
  track.textContent = course ? `${course.title} · ${index + 1} / ${course.lectures.length}` : "";
  track.href = course ? courseLink(course) : "/";
  let previousId = precedingLecture(catalog.courses, course?.id, row.id).previous;
  let nextId = next;
  let nextCourse = course?.id;
  let queued = false;
  if (playingQueueEntry) {
    const entries = await listeningQueue.read().catch(() => []);
    if (token !== playbackRouteToken) return;
    const queueIndex = entries.findIndex((entry) => entry.id === playingQueueEntry?.id);
    nextId = queueIndex >= 0 ? entries[queueIndex + 1]?.lecture_id : null;
    nextCourse = byId(nextId)?.collection_id;
    previousId = listeningQueue.previousEntry(entries, playingQueueEntry.id)?.lecture_id;
    queued = true;
    track.hidden = false;
    track.textContent = "Listening queue";
    track.href = workspaceURL("/listening#listening-queue");
  }
  const previousRow = byId(previousId);
  $("previous-lecture").disabled = !previousRow;
  $("previous-lecture").title = previousRow ? "Previous lecture: " + previousRow.title : "No previous installed lecture";
  $("previous-lecture").setAttribute("aria-label", previousRow ? "Play previous: " + previousRow.title : "No previous installed lecture");
  const nextRow = byId(nextId);
  $("next-lecture").disabled = !nextRow;
  $("next-lecture").title = nextRow ? "Next lecture: " + nextRow.title : "No next installed lecture";
  const upNext = $("up-next");
  upNext.replaceChildren(nextRow
    ? link(`Next${queued ? " in queue" : ""}: ${nextRow.title}`, lectureLink(nextRow.id, nextCourse))
    : document.createTextNode(nextId ? "Next lecture is not installed on this server"
      : queued ? "End of listening queue" : course ? "Last lecture in this collection" : "Standalone lecture"));
  $("next-lecture").setAttribute("aria-label", nextRow ? "Play next: " + nextRow.title : "No next installed lecture");
  upNext.title = upNext.textContent;
}
const optionsToggle = $("toggle-player-options");
function showPlayerOptions(open) {
  $("player-options").hidden = !open;
  $("player").classList.toggle("player-expanded", open);
  optionsToggle.setAttribute("aria-expanded", String(open));
  optionsToggle.textContent = open ? "Less" : "More";
  optionsToggle.setAttribute("aria-label", open ? "Less — close playback controls" : "More playback controls");
}
optionsToggle.onclick = () => showPlayerOptions($("player-options").hidden);
const menuToggle = $("toggle-library-menu");
function showLibraryMenu(open) {
  menuToggle.setAttribute("aria-expanded", String(open));
  $("library-menu").hidden = !open;
}
menuToggle.onclick = () => showLibraryMenu(menuToggle.getAttribute("aria-expanded") !== "true");
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || document.querySelector("dialog[open]")) return;
  if (!$("library-menu").hidden) { showLibraryMenu(false); menuToggle.focus(); }
  else if (!$("player-options").hidden) { showPlayerOptions(false); optionsToggle.focus(); }
});
new ResizeObserver(([entry]) => {
  document.documentElement.style.setProperty("--player-height", (entry.borderBoxSize?.[0]?.blockSize ?? $("player").offsetHeight) + "px");
}).observe($("player"));
async function loadListeners() {
  const data = await api("/api/listeners");
  if (data.aliases?.[profile]) {
    const old = profile;
    profile = data.aliases[profile];
    migrateLearningState(old, profile);
    migrateReactions(old, profile);
    store("listener", profile);
    const pending = getStored("pending:" + profile, []);
    const known = new Set(pending.map((event) => event.update_id));
    store(
      "pending:" + profile,
      pending.concat(
        getStored("pending:" + old, []).filter(
          (event) => !known.has(event.update_id),
        ),
      ),
    );
  }
  $("listener").replaceChildren(
    el("option", { value: "", text: "This device" }),
    ...data.profiles.map((p) => el("option", { value: p.id, text: p.name })),
  );
  if (!data.profiles.some((p) => p.id === profile)) profile = "";
  $("listener").value = profile;
  pendingConflict = null;
  $("progress-conflict").hidden = true;
  progress = getStored("progress:" + contextKey(), {});
  reactions = new ReactionState(profile);
  const reactionLoad = reactions.load();
  if (profile) {
    const remote = await api("/api/listeners/" + profile + "/progress");
    const pending = getStored("pending:" + profile, []);
    progress = mergeSharedProgress(
      remote,
      getStored("progress:" + profile, {}),
      pending,
    );
    persistProgress();
    await flushProgress();
  }
  await reactionLoad;
}
async function selectListener(id) {
  player.save();
  playingQueueEntry = null;
  await saveChain;
  profile = id;
  store("listener", profile);
  await loadListeners();
  await render();
  updatePlaybackRoute();
}
$("listener").onchange = () =>
  selectListener($("listener").value).catch((error) => message(error.message));
$("add-listener").onclick = () => $("listener-dialog").showModal();
$("listener-cancel").onclick = () => $("listener-dialog").close();
$("listener-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    const row = await post("/api/listeners", {
      name: $("listener-name").value,
    });
    $("listener-dialog").close();
    $("listener-name").value = "";
    await selectListener(row.id);
  } catch (e) {
    message(e.message);
  }
};
let production;
const browser = new CatalogBrowser({
  catalog: () => catalog,
  progress: () => progress,
  listener: () => profile || "device",
  link,
  button,
  byId,
  ready,
  badge,
  courseLink,
  lectureLink,
  play: (href) => navigate(href, true),
  enqueue: enqueueEntries,
  updateCatalog: (control) => {
    clearTimeout(searchLoad);
    const wanted = catalogView(pagePath(), location.search);
    if (currentCatalogView === fullView || wanted === currentCatalogView) return false;
    const label = control?.getAttribute("aria-label");
    const selection = control?.matches("input[type=search]") ? [control.selectionStart, control.selectionEnd] : null;
    const update = () => render().then(() => {
      if (!label || control.isConnected || document.activeElement !== document.body) return;
      const replacement = document.querySelector(`main [aria-label="${CSS.escape(label)}"]`);
      replacement?.focus({ preventScroll: true });
      if (replacement && selection) replacement.setSelectionRange(...selection);
    });
    if (wanted.startsWith("?view=search&")) {
      const destination = location.href;
      searchLoad = setTimeout(() => { if (location.href === destination) update(); }, 220);
    } else update();
    return true;
  },
});
const browse = () => browser.browse($("main"));
const coursePage = (id) => browser.collection($("main"), id);
async function lecturePage(id, autoplay = false, token = ++renderToken) {
  $("main").replaceChildren(
    title(byId(id)?.title || "Loading lecture…"),
    description("Loading lecture…"),
  );
  const release = new URLSearchParams(location.search).get("release");
  const [requested, view] = await Promise.all([
    api("/api/library/lectures/" + encodeURIComponent(id) + (release ? "?" + new URLSearchParams({ release }) : "")),
    loadPageModule(() => import("./lecture-audio.mjs"), token),
  ]);
  if (!view || token !== renderToken) return;
  const pageURL = new URL(location.href);
  if (id !== requested.id || pageURL.searchParams.has("course")) {
    pageURL.pathname = lectureURL(requested.id);
    pageURL.searchParams.delete("course");
    history.replaceState(history.state, "", pageURL);
  }
  id = requested.id;
  // The detail view uses the current publication inventory, never the player's
  // immutable (possibly in-progress or superseded) recording snapshot.
  const row = requested;
  if (row.kind === "presentation") {
    location.href = "/presentations?deck=" + encodeURIComponent(row.deck);
    return;
  }
  const currentCourse = customReader ? null : requested.collection_id;
  const position = player.row?.id === id && player.row.spoken_sha256 === row.spoken_sha256
    ? player.position() : null;
  if (lectureAudio && lectureAudio !== player.lectureController) lectureAudio.dispose();
  let refreshTranscript = () => {};
  const audio = new view.LectureAudio({
    row,
    player,
    progress: position || progress[id],
    message,
    course: currentCourse,
    archived: Boolean(release && byId(id)?.spoken_sha256 !== row.spoken_sha256),
    historical: Boolean(release),
    preservePlayback: autoplay === "locate",
    targetVariant: new URLSearchParams(location.search).get("narrator"),
    active: () => token === renderToken,
    onChange: () => refreshTranscript(),
    onActivate: () => {
      if (playingQueueEntry?.lecture_id !== id) playingQueueEntry = null;
      queueMicrotask(updatePlaybackRoute);
    },
  });
  lectureAudio = audio;
  audio.ready.catch((error) => {
    if (token === renderToken) message(error.message);
  });
  audio.ready
    .then(() => {
      if (token === renderToken) updatePlaybackRoute();
    })
    .catch(() => {});
  const course = catalog.courses.find((c) => c.id === currentCourse);
  const packId = lecturePackId(row);
  const pack = catalog.packs.find(candidate => candidate.id === packId);
  const returnTo = collectionReturnPath(new URLSearchParams(location.search).get("return"), course?.id, location.origin)
    || (course ? courseLink(course) : "/");
  const details = el("div", {},
    course ? el("p", { class: "muted" }, "Collection · ",
      link(course.series_title || course.title, courseLink(course))) : null,
    customReader ? el("p", { class: "muted", text: "Custom workspace reading · not in official content packs" }) : el("p", { class: "muted" }, "Content pack · ",
      link(pack?.title || packId, "/lectures?" + new URLSearchParams({ pack: packId }))),
    topicLinks(row.tags, link, 8),
  );
  const about = el("details", { class: "lecture-about" }, el("summary", { text: customReader ? "About this reading" : "About this lecture" }));
  const top = el(
    "div",
    { class: "lecture-header" },
    customReader ? link("← Custom reader", "/") : returnTo.split(/[?#]/)[0] === "/stats" ? link("← Content stats", returnTo)
      : returnTo.split(/[?#]/)[0] === "/topic-graph" ? link("← Topic graph", returnTo)
      : returnTo.split(/[?#]/)[0] === "/metadata-audit" ? link("← Metadata review", returnTo)
      : returnTo.split("?")[0] === "/lectures" ? link("← All lectures", returnTo)
      : course ? link("← " + course.title, returnTo) : link("Library", "/"),
    title(row.title),
    creatorLine(row, link),
    el("p", { class: "lecture-length muted", text: `About ${row.estimated_minutes} min · ${row.words.toLocaleString()} words` }),
  );
  if (row.description) details.prepend(description(row.description));
  if (row.chronology) {
    const dates = el("div", { class: "lecture-dates" });
    for (const axis of Object.keys(dateAxes)) if (row.chronology[axis]) {
      dates.append(chronologyLine(row, axis));
      if (row.chronology[axis].note) dates.append(el("p", { class: "muted", text: row.chronology[axis].note }));
    }
    details.append(dates);
  }
  top.append(el("div", { id: "transcript-update", class: "notice", role: "status", hidden: !release },
    release ? "You are viewing a saved revision. " : "A revised transcript is available. ",
    link("Open current transcript", lectureLink(id, currentCourse)),
  ));
  const saved = progress[id];
  const previousRelease = saved?.spoken_sha256 && saved.spoken_sha256 !== row.spoken_sha256
    ? saved.release : null;
  if (!release && requested.earlier_audio_release)
    top.append(el("div", { id: "earlier-audio-notice", class: "notice" },
      "The spoken text was revised. Audio for the revised transcript still needs preparation. ",
      link("Open earlier recording", recordingLink(id, currentCourse, requested.earlier_audio_release)),
    ));
  if (saved?.legacy) {
    const legacyActions = el("div", { class: "actions" });
    top.append(
      el(
        "div",
        { class: "notice" },
        `The old reader saved passage ${saved.legacy.page_index + 1}, without source or narrator revisions. Its original history is retained. `,
        legacyActions,
      ),
    );
    audio.ready
      .then(() => {
        if (token !== renderToken || !player.recording) return;
        legacyActions.append(
          button("Resume approximately", () => {
            const position = approximateLegacyPosition(saved, player.recording);
            player.play(position.index, position.seconds);
            message(
              "This is an approximate position from the old reader's selected passage.",
            );
          }),
          button("Start from beginning", () => player.play(0, 0)),
        );
      })
      .catch(() => {});
  }
  if (!release && previousRelease && previousRelease !== requested.earlier_audio_release)
    top.append(el("div", { class: "notice" },
      "Your saved position belongs to an earlier transcript. ",
      link("Open your saved revision", recordingLink(id, currentCourse, previousRelease)),
    ));
  top.append(audio.root, el("div", { class: "lecture-actions actions" },
    el("a", { href: "#lecture-transcript", text: "Read transcript" }),
    button("Add to listening queue", () => listeningQueue.add(id, audio.course)),
  ));
  const cover = visualFigure(requested.visuals?.cover,
    "(max-width: 520px) calc(100vw - 2rem), (max-width: 860px) 30rem, 23rem");
  if (row.deck && catalog.legacy) details.append(el("p", {}, el("a", {
    href: "/presentations?deck=" + encodeURIComponent(row.deck), text: "Open slides and handouts", target: "_blank", rel: "noopener",
  })));

  if (row.companions?.length)
    details.append(
      el(
        "section",
        {},
        el("h2", { text: "Companion files" }),
        ...row.companions.map((item) =>
          el(
            "p",
            {},
            el("a", { href: item.url, text: item.title, download: "" }),
            ` · ${item.role === "source" ? "Source" : "Prepared"}`,
            item.stale ? " · prepared for an earlier transcript" : "",
            item.attribution
              ? el("span", {
                  class: "muted",
                  text:
                    " · " +
                    (typeof item.attribution === "string"
                      ? item.attribution
                      : JSON.stringify(item.attribution)),
                })
              : null,
          ),
        ),
      ),
    );
  let loadingDetails = false;
  about.addEventListener("toggle", async () => {
    if (!about.open || loadingDetails) return;
    loadingDetails = true;
    try {
      const hasSlides = catalog.capabilities?.slide_companions ||
        row.companions?.some(item => item.role === "prepared" && item.media_type === "text/html");
      const [tags, slides] = await Promise.all([
        row.tag_paths?.length && import("./tag-browser.mjs"),
        hasSlides && import("./slide-companions.mjs"),
      ]);
      if (!about.isConnected) return;
      if (tags) details.append(tags.lectureTagPaths(row, link));
      if (slides) slides.showSlideCompanions(details, row, { message });
    } catch (error) {
      loadingDetails = false;
      if (token === renderToken) message(error.message);
    }
  });
  const text = el("section", {
    class: "transcript",
    "aria-labelledby": "lecture-transcript",
  });
  const transcriptHeading = el("h2", { id: "lecture-transcript", tabindex: "-1", text: "Transcript" });
  let renderedTranscript;
  refreshTranscript = () => {
    const recording = player.row?.id === row.id && sameTranscript(row, player.row)
      ? player.recording : null;
    const toolsAvailable = Boolean(recording && audio.data?.tools_available);
    if (renderedTranscript?.recording === recording && renderedTranscript.toolsAvailable === toolsAvailable)
      return;
    renderedTranscript = { recording, toolsAvailable };
    text.replaceChildren(transcriptHeading);
    delete text.dataset.recording;
    delete text.dataset.lecture;
    const inline = requested.visuals?.inline || [];
    let figureIndex = 0, wordOffset = 0;
    const addVisuals = (parent, spoken) => {
      if (figureIndex === inline.length) return;
      wordOffset += words(spoken);
      while (figureIndex < inline.length && inline[figureIndex].after_word <= wordOffset) {
        const figure = visualFigure(inline[figureIndex++].figure);
        if (figure) parent.append(figure);
      }
    };
    if (recording) {
      text.dataset.lecture = row.id;
      text.dataset.recording = recording.id;
      const available = new Set(recording.segments.map((segment) => segment.index));
      recording.pages.forEach((_, index) => {
        const node = el("section", {
          class: "passage" + (player.index === index ? " active" : ""),
          "data-index": index,
        });
        const parts = recordingTranscriptParts(player.row, recording, index);
        parts.forEach((part, partIndex) => {
          const heading =
            part.kind === "heading"
              ? el("h" + Math.min(6, Math.max(2, (part.level || 1) + 1)), {
                  class:
                    "transcript-heading" +
                    (part.level === 1 ? " transcript-title" : ""),
                })
              : null;
          if (part.spoken === false) {
            heading.textContent = part.text;
            node.append(heading);
            return;
          }
          const sentence = part.text,
            sentenceIndex = part.sentence;
          const seek = () => player.seekSentence(index, sentenceIndex);
          const trailing = sentence.match(/\s*$/)[0];
          const content = el("span", {
            class: "speech-segment",
            role: "button",
            tabindex: "0",
            "data-sentence": sentenceIndex,
            "aria-label":
              part.kind === "heading"
                ? "Listen from heading: " + sentence.trim()
                : `Listen from sentence ${sentenceIndex + 1} in passage ${index + 1}`,
            "aria-disabled": !available.has(index) && !toolsAvailable,
            text: sentence.slice(0, sentence.length - trailing.length),
            onclick: seek,
            onkeydown: (event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                seek();
              }
            },
          });
          if (heading) {
            heading.append(content);
            node.append(heading);
          } else {
            node.append(
              content,
              parts[partIndex + 1]?.kind === "heading" ? "" : trailing,
            );
          }
          addVisuals(node, sentence);
        });
        text.append(node);
      });
      text.append(
        el("p", {
          class: "muted",
          text: "Select a sentence to seek. Highlights interpolate within recorded speech chunks when available; sentence positions are approximate.",
        }),
      );
    } else {
      for (const block of transcriptBlocks(
        row.transcript,
        row.transcript_headings || [],
      )) {
        if (block.kind === "heading") {
          text.append(
            el("h" + Math.min(6, Math.max(2, (block.level || 1) + 1)), {
              class:
                "transcript-heading" +
                (block.level === 1 ? " transcript-title" : ""),
              text: block.text.trimEnd(),
            }),
          );
          if (block.spoken !== false) addVisuals(text, block.text);
        } else {
          for (const paragraph of block.text.split(/\n\s*\n/)) {
            if (!paragraph.trim()) continue;
            text.append(el("p", { text: paragraph }));
            addVisuals(text, paragraph);
          }
        }
      }
    }
    player.update();
  };
  refreshTranscript();
  const side = el("aside", { class: "sidebar" });
  if (!customReader) side.append(feedbackForm(row));
  const transcriptLink = el("a", {
    href:
      workspaceURL("/api/library/lectures/" +
      encodeURIComponent(id) +
      "/transcript.txt?release=" +
      row.origin.release),
    text: "Plain text transcript",
    target: "_blank",
  });
  side.append(
    el(
      "section",
      {},
      transcriptLink,
      el("p", {}, el("a", {
        href: workspaceURL("/api/library/lectures/" + encodeURIComponent(row.id) + "?" + new URLSearchParams({ release: row.origin.release })),
        text: "Raw lecture data (JSON)", target: "_blank", rel: "noopener noreferrer",
      })),
      el(
        "p",
        {},
        link(
          "Prepare another recording",
          "/production?lecture=" + encodeURIComponent(id),
        ),
      ),
    ),
  );
  if (!customReader) {
  side.append(el("p", {}, link("Explore related lectures", "/learning-map?" + new URLSearchParams({ lecture: id }))));
  side.append(el("p", {}, link("Plan prerequisites & learning order", "/learning-plan?" + new URLSearchParams({ goal: id, ...(currentCourse ? { collection: currentCourse } : {}) }))));
  const resources = (
    Array.isArray(row.metadata?.related_resources)
      ? row.metadata.related_resources
      : []
  )
    .filter((r) => r && typeof r === "object")
    .map((r) => ({ ...r, source: row.sources?.[r.source_id] }))
    .filter((r) => r.source && /^https?:\/\//.test(r.source.url));
  side.append(el("details", { class: "further-reading" },
    el("summary", { text: "Further reading" }),
    el("p", {}, link("Open further reading page", "/references?" + new URLSearchParams({ lecture_id: row.id, release: row.origin.release }))),
    resources.length ? el("ul", {}, ...resources.map(resource => el("li", {},
      el("a", { href: resource.source.url, text: resource.source.title, target: "_blank", rel: "noopener noreferrer" }),
      resource.reason ? el("p", { class: "muted", text: resource.reason }) : null)))
      : el("p", { class: "muted", text: "Open the reading page for the lecture’s full source records and notes." })));

  }
  side.append(
    el(
      "details",
      {},
      el("summary", { text: "Source and revision" }),
      el("pre", {
        text: JSON.stringify(
          {
            id: row.id,
            revision: row.revision,
            release: row.origin.release,
            metadata: row.metadata,
          },
          null,
          2,
        ),
      }),
    ),
  );
  const sidebarOpen = getStored("lecture-sidebar-open", window.matchMedia("(min-width: 761px)").matches);
  const tools = el("details", { class: "lecture-tools", open: sidebarOpen },
    el("summary", { text: customReader ? "Reading tools" : "Lecture tools & feedback" }), side);
  const layout = el("div", { class: "lecture-layout" + (sidebarOpen ? "" : " sidebar-collapsed") }, tools, text);
  let previousOpen = tools.open;
  tools.addEventListener("toggle", () => {
    layout.classList.toggle("sidebar-collapsed", !tools.open);
    if (tools.open !== previousOpen) store("lecture-sidebar-open", tools.open);
    previousOpen = tools.open;
  });
  about.append(details);
  top.append(about);
  $("main").replaceChildren(
    cover ? el("div", { class: "illustrated-lecture" }, top, cover) : top,
    layout,
  );
  player.update();
  if (autoplay && autoplay !== "locate") {
    await audio.ready;
    if (token === renderToken) {
      const restart = Boolean(playingQueueEntry || autoplay === "prepared" || progress[id]?.completed);
      if (autoplay === "prepared") audio.playPrepared(restart ? 0 : null, restart ? 0 : null);
      else audio.play(restart ? 0 : null, restart ? 0 : null);
    }
  }
}
function feedbackForm(row) {
  const key = "feedback:" + row.id + ":" + row.revision;
  let draft = getStored(key, {
    text: "",
    id: randomId(),
    created_at: new Date().toISOString(),
  });
  const textarea = el("textarea", {
    rows: "5",
    maxlength: "10000",
    placeholder: "What was unclear, incorrect, or helpful?",
    "aria-label": "Lecture feedback",
  });
  textarea.value = draft.text;
  const context = () => {
    const pos = player.row?.id === row.id ? player.position() : null;
    return {
      lecture_id: row.id,
      release:
        pos?.revision === row.revision ? pos.release : row.origin.release,
      revision: row.revision,
      recording_id: pos?.revision === row.revision ? pos.recording_id : null,
      segment: pos?.segment,
      seconds: pos?.seconds,
    };
  };
  textarea.oninput = () => {
    if (textarea.value && !draft.context) draft.context = context();
    if (!textarea.value) delete draft.context;
    draft.text = textarea.value;
    store(key, draft);
  };
  const status = el("p", { role: "status", class: "muted" });
  const form = el(
    "form",
    {},
    el("h3", { text: "Lecture feedback" }),
    reactionControls(row, reactions),
    textarea,
    el("button", { type: "submit", text: "Save feedback" }),
    status,
  );
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (!textarea.value.trim()) return;
    try {
      if (draft.sent_text !== undefined && draft.sent_text !== textarea.value) {
        draft.id = randomId();
        draft.created_at = new Date().toISOString();
      }
      draft.sent_text = textarea.value;
      store(key, draft);
      const payload = {
        id: draft.id,
        created_at: draft.created_at,
        ...(draft.context || context()),
        text: textarea.value,
      };
      await post("/api/library/feedback", payload);
      store(key, null);
      textarea.value = "";
      draft = {
        text: "",
        id: randomId(),
        created_at: new Date().toISOString(),
      };
      status.textContent = "Feedback saved for this revision.";
    } catch (e) {
      status.textContent = e.message;
    }
  };
  return form;
}
function downloadJSON(data, filename) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  const a = el("a", { href: url, download: filename });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function listeningPage() {
  const main = $("main");
  main.replaceChildren(
    title("Listening history"),
    description(
      profile
        ? "Progress is shared with devices using this listener."
        : "This device remembers your progress. Choose a named listener to share it with other devices.",
    ),
  );
  main.append(el("div", { class: "actions" },
    link("Listening queue", "/listening#listening-queue"),
    link("Browse library", "/")),
    description("Your latest saved place in each lecture, including completed lectures, most recent first."));
  let oldPositions = [];
  try {
    oldPositions = (customReader ? [] : legacyPositions(localStorage)).filter(
      (position) => !progress[position.lecture_id],
    );
  } catch {}
  if (oldPositions.length)
    main.append(
      button(`Import old reader history (${oldPositions.length})`, async () => {
        store("legacy-reader-history", legacyPositions(localStorage));
        for (const position of oldPositions) saveCheckpoint(position);
        await saveChain;
        await render();
        message(
          "Old selected pages imported. Source and narrator revisions remain unknown; existing positions and old browser records are unchanged.",
        );
      }),
    );
  const values = recentListening(progress);
  const params = new URLSearchParams(location.search);
  const search = el("input", { type: "search", "aria-label": "Search listening history", placeholder: "Find a lecture or collection", value: params.get("q") || "", class: "library-search" });
  const status = el("select", { "aria-label": "Listening status" },
    el("option", { value: "", text: "All listening" }),
    el("option", { value: "in-progress", text: "In progress" }),
    el("option", { value: "completed", text: "Completed" }));
  status.value = ["completed", "in-progress"].includes(params.get("status")) ? params.get("status") : "";
  const count = el("small", { role: "status", "aria-live": "polite" });
  const list = el("ul", { class: "list", id: "listening-history", tabindex: "-1" });
  const updateHistory = () => {
    const url = new URL(location.href);
    if (search.value) url.searchParams.set("q", search.value); else url.searchParams.delete("q");
    if (status.value) url.searchParams.set("status", status.value); else url.searchParams.delete("status");
    history.replaceState(history.state, "", url);
    const q = search.value.trim().toLocaleLowerCase();
    const shown = values.filter((p) => {
      const row = byId(p.lecture_id);
      const course = catalog.courses.find((candidate) => candidate.id === row?.collection_id);
      return (!status.value || Boolean(p.completed) === (status.value === "completed"))
        && (!q || `${p.lecture_id} ${row?.title || ""} ${course?.title || ""} ${course?.series_title || ""}`.toLocaleLowerCase().includes(q));
    });
    list.replaceChildren(...shown.map((p) => {
      const item = browser.historyItem(p);
      item.querySelector(".history-actions").append(
        button(p.completed ? "Mark unplayed" : "Mark complete", () => {
          saveCheckpoint({
            ...p,
            completed: !p.completed,
            explicit_completion: true,
          });
          render();
        }),
      );
      return item;
    }));
    count.textContent = `${shown.length} of ${values.length} lectures`;
    if (values.length && !shown.length) list.append(el("li", { text: "No matching lectures. Change the search or listening status." }));
  };
  search.addEventListener("input", updateHistory);
  status.addEventListener("change", updateHistory);
  main.append(search, el("div", { class: "filters" }, el("label", {}, "Status", status)), count, list);
  updateHistory();
  if (!values.length)
    main.append(
      description("Start a lecture to build your listening history."),
    );
  const queuePanel = el("section", { class: "section", id: "listening-queue", tabindex: "-1" });
  main.append(queuePanel);
  listeningQueue.render(queuePanel);
  if (profile) {
    if (!customReader) main.append(
      button("Export listener history", async () =>
        downloadJSON(
          await api("/api/listeners/" + profile + "/export"),
          "listener-history.json",
        ),
      ),
    );
    main.append(
      button("Forget listener on this device", async () => {
        player.save();
        await saveChain;
        profile = "";
        store("listener", "");
        await loadListeners();
        render();
      }),
    );
    main.append(
      button("Copy device history and queue into this listener", async () => {
        const guest = getStored("progress:device", {});
        for (const [id, position] of Object.entries(guest))
          if (!progress[id]) saveCheckpoint(position);
        for (const entry of getStored("queue:device", []))
          await listeningQueue.edit({ action: "add", entry });
        await saveChain;
        message(
          "Device queue copied; history copied where this listener had no existing position.",
        );
        render();
      }),
    );
  }
  if (!customReader) {
  const input = el("input", {
    type: "file",
    accept: ".json",
    "aria-label": "Import listener history",
  });
  input.onchange = async () => {
    try {
      const p = await post(
        "/api/listeners/import",
        JSON.parse(await input.files[0].text()),
      );
      profile = p.id;
      store("listener", profile);
      await loadListeners();
      render();
    } catch (e) {
      message(e.message);
    }
  };
  main.append(
    el(
      "section",
      { class: "section" },
      el("h2", { text: "Move listening history" }),
      description(
        "Content packs and personal listening history travel separately.",
      ),
      el("label", {}, "Import listener history", input),
    ),
  );
  }
}
function packsPage(deploymentControls, showStorage) {
  const main = $("main");
  const packLectures = new Map();
  for (const row of catalog.lectures) {
    const packId = lecturePackId(row);
    if (!packLectures.has(packId)) packLectures.set(packId, []);
    packLectures.get(packId).push(row);
  }
  main.replaceChildren(
    title("Content packs"),
    el("p", { class: "intro" }, "Manage bundles of transcripts, metadata, and any included recordings. ",
      link("Browse collections in the Library", "/#library-categories"), " to find something to listen to."),
    bulkAudioControl(catalog.lectures, "Whole library", { byId }),
  );
  main.append(
    el(
      "div",
      { class: "grid" },
      ...catalog.packs.map((pack) =>
        el(
          "article",
          { class: "card", "data-pack": pack.id },
          el("h3", {}, link(pack.title, "/lectures?" + new URLSearchParams({ pack: pack.id }))),
          el("p", {}, link("Browse pack inventory", "/lectures?" + new URLSearchParams({ pack: pack.id }))),
          el("p", { "data-coverage": "", class: "muted" }),
          bulkAudioControl(packLectures.get(pack.id) || [], pack.title || pack.id, { byId }),
          el("p", { text: pack.id }),
          el("span", {
            class: "badge",
            text: pack.source ? "Live authored sources" : "Installed release",
          }),
          packExportControls(pack),
          el(
            "details",
            {},
            el("summary", { text: "Release details" }),
            el("pre", { text: JSON.stringify(pack, null, 2) }),
          ),
        ),
      ),
    ),
  );
  main.append(deploymentControls(catalog));
  const storage = el("section", { class: "section" });
  main.append(storage);
  showStorage(storage, main, catalog);
  const path = el("input", {
    type: "text",
    placeholder: "/path/to/pack-or-archive.zip",
    "aria-label": "Pack path on this server",
  });
  const form = el(
    "form",
    { class: "section" },
    el("h2", { text: "Install a transferred pack" }),
    el("label", {}, "Directory or archive on this server", path),
    el("button", { type: "submit", text: "Install pack" }),
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await post("/api/library/packs", { path: path.value });
      await refresh(true);
      render();
      message("Pack installed.");
    } catch (error) {
      message(error.message);
    }
  };
  main.append(
    form,
    el(
      "section",
      { class: "section" },
      el("h2", { text: "Library status" }),
      link("Browse all references", "/references"),
      button("Refresh packs", async () => {
        await refresh(true);
        render();
      }),
      ...catalog.errors.map((error) =>
        el("p", { class: "notice error", text: error }),
      ),
    ),
  );
  main.append(
    el(
      "section",
      { class: "section" },
      el("h2", { text: "Feedback for revision work" }),
      link("Review feedback", "/feedback"),
      button("Export feedback", async () =>
        downloadJSON(
          await api("/api/library/feedback"),
          "lecture-feedback.json",
        ),
      ),
    ),
  );
  const feedbackFile = el("input", {
    type: "file",
    accept: ".json",
    "aria-label": "Import editorial feedback",
  });
  feedbackFile.onchange = async () => {
    try {
      const result = await post(
        "/api/library/feedback/import",
        JSON.parse(await feedbackFile.files[0].text()),
      );
      message(`${result.added} feedback events added.`);
    } catch (e) {
      message(e.message);
    }
  };
  main.append(
    el(
      "label",
      {},
      "Import feedback and editorial status events",
      feedbackFile,
    ),
  );
}
function packExportControls(pack) {
  const includeAudio = el("input", { type: "checkbox", checked: true });
  const status = el("p", { class: "muted", role: "status", "aria-live": "polite" });
  const download = button("Create downloadable ZIP", async () => {
    download.disabled = true;
    status.textContent = "Preparing pack download…";
    try {
      const result = await post("/api/library/exports", { pack_id: pack.id, source_only: !includeAudio.checked });
      const file = el("a", { href: result.url, download: result.filename, text: "Download " + result.filename });
      status.replaceChildren(file, el("small", { text: `${result.lectures} lectures · ${result.recordings} recordings` }));
      file.click();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      download.disabled = false;
    }
  });
  return el("details", { class: "pack-export" }, el("summary", { text: "Transfer this pack" }),
    el("p", { class: "muted", text: "Download transcripts, notes, companions, and optionally all published audio. Listening history travels separately." }),
    el("label", { class: "check" }, includeAudio, "Include prepared audio"), download, status,
  );
}
// Scroll is transient UI state. Writing it to history during a scroll gesture
// can exhaust the browser's History API limit before the next link is tapped.
const scrollPositions = new Map();
function entryId(state) {
  if (state?.libraryEntry) return state.libraryEntry;
  const id = randomId();
  try { history.replaceState({ ...state, libraryEntry: id }, ""); } catch {}
  return id;
}
let activeEntry = entryId(history.state);
function rememberScroll() {
  scrollPositions.set(activeEntry, window.scrollY);
}
async function navigate(path, autoplay = false, focusSelector = null) {
  path = workspaceURL(path);
  if (!customReader && path.startsWith("/custom-reader/")) { location.assign(path); return; }
  showLibraryMenu(false);
  rememberScroll();
  const entry = randomId();
  try {
    history.pushState({ libraryEntry: entry }, "", path);
  } catch {
    location.assign(path);
    return;
  }
  if (history.state?.libraryEntry !== entry) {
    location.assign(path);
    return;
  }
  activeEntry = entry;
  const token = ++navigationToken;
  const rendering = render(autoplay);
  if (!location.hash) window.scrollTo(0, 0);
  const control = focusSelector && document.querySelector(focusSelector);
  if (control) control.focus({ preventScroll: true });
  await rendering;
  if (token !== navigationToken) return;
  if (!control) $("main").focus({ preventScroll: true });
  if (!revealAnchor()) window.scrollTo(0, 0);
}
document.addEventListener("click", (event) => {
  if (!$("library-menu").hidden && !event.target.closest("#library-menu, #toggle-library-menu"))
    showLibraryMenu(false);
  const a = event.target.closest("a[data-nav]");
  if (a?.getAttribute("aria-disabled") === "true") { event.preventDefault(); return; }
  if (
    !a || event.defaultPrevented || a.hasAttribute("download") ||
    (a.target && a.target !== "_self") ||
    event.ctrlKey ||
    event.metaKey ||
    event.shiftKey ||
    event.altKey ||
    event.button !== 0
  )
    return;
  event.preventDefault();
  navigate(a.getAttribute("href"));
});
window.addEventListener("popstate", async (event) => {
  showLibraryMenu(false);
  activeEntry = entryId(event.state);
  const scroll = scrollPositions.get(activeEntry) ?? event.state?.scroll ?? 0;
  const token = ++navigationToken;
  if (renderedLectureURL === pagePath() + location.search) {
    if (!revealAnchor()) window.scrollTo(0, scroll);
    return;
  }
  await render();
  if (token !== navigationToken) return;
  $("main").focus({ preventScroll: true });
  if (!revealAnchor()) window.scrollTo(0, scroll);
});
window.addEventListener("hashchange", () => revealAnchor());
history.scrollRestoration = "manual";
window.addEventListener("scroll", rememberScroll, { passive: true });
// Go to any lecture, collection, recent page, favorite or unfinished lecture,
// using the compact catalog already loaded (no request).
function quickOpen() {
  showLibraryMenu(false);
  const rows = navigationCatalog || catalog;
  openQuickOpen({
    navigate: (path) => path.startsWith("/presentations") ? location.assign(path) : navigate(path),
    sections: (query) => quickOpenSections(query, {
      lectures: rows.lectures, courses: rows.courses, progress,
      favorite: (id) => reactions.value(id, "favorite"),
      visits: recentVisits(),
      paths: {
        lecture: (id) => lectureLink(id),
        collection: (id) => courseLink({ id }),
        search: (term) => customReader ? "/" : "/?" + new URLSearchParams({ q: term }),
      },
    }),
  });
}
$("find-library").addEventListener("click", quickOpen);
document.addEventListener("keydown", (event) => {
  if (document.querySelector("dialog[open]")) return;
  if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === "k") {
    event.preventDefault();
    quickOpen();
  } else if (event.key === "/" && !event.ctrlKey && !event.metaKey && !event.altKey &&
    !event.target.closest("input, textarea, select, [contenteditable]")) {
    event.preventDefault();
    const search = document.querySelector("#collection-search, .library-search");
    if (search) search.focus(); else quickOpen();
  }
});
async function render(autoplay = false) {
  const token = ++renderToken;
  const path = pagePath();
  renderedLectureURL = null;
  message("");
  for (const a of document.querySelectorAll(".site-header nav a")) {
    const href = a.getAttribute("href");
    if (customReader && href === "/custom-reader/") { a.setAttribute("aria-current", path === "/" ? "page" : "location"); continue; }
    const localHref = customReader && href.startsWith(workspacePrefix + "/") ? href.slice(workspacePrefix.length) : href;
    let current = localHref === path && !(customReader && href === "/") ? "page" : "false";
    if (href === "/" && /^\/(collections|courses)(\/|$)/.test(path))
      current = ["/collections", "/courses"].includes(path) ? "page" : "location";
    if (href === "/lectures" && path.startsWith("/lectures/"))
      current = "location";
    a.setAttribute("aria-current", current);
  }
  try {
    const load = routeModules.get(path);
    const requested = catalogView(path, location.search);
    const needed = catalogDetails.has(fullView) ? fullView : requested;
    if (needed !== navigationView && !catalogDetails.has(needed)) message("Loading library details…");
    const [view, next] = await Promise.all([load && loadPageModule(load, token), loadCatalog(needed)]);
    if (token !== renderToken || requested !== catalogView(pagePath(), location.search) || (load && !view)) return;
    useCatalog(next, needed);
    message("");
    if (path === "/lectures") view.renderAllLectures($("main"), catalog, { item: (row, axis) => browser.item(row, null, axis), link, reactions, byId });
    else if (path.startsWith("/courses/") || path.startsWith("/collections/"))
      coursePage(
        decodeURIComponent(
          path.slice(path.startsWith("/collections/") ? 13 : 9),
        ),
      );
    else if (path.startsWith("/lectures/"))
      await lecturePage(
        path.slice(10).split("/").map(decodeURIComponent).join(":"),
        autoplay,
        token,
      );
    else if (path === "/listening") listeningPage();
    else if (path === "/packs") {
      const [{ deploymentControls }, { showStorage }] = await Promise.all([import("./deployment.mjs"), import("./storage.mjs")]);
      if (token !== renderToken) return;
      packsPage(deploymentControls, showStorage);
    }
    else if (path === "/word-cloud") view.renderWordCloud($("main"), catalog, { link });
    else if (path === "/stats") view.renderStats($("main"), catalog, { link, refresh: async () => {
      try { await refresh(true); if (pagePath() === "/stats") await render(); }
      catch (error) { message(error.message); }
    } });
    else if (path === "/feedback")
      await view.reviewFeedback($("main"), catalog.lectures);
    else if (path === "/references") await view.referencesPage($("main"), catalog);
    else if (path === "/learning-map") await view.renderLearningMap($("main"), { link, navigate });
    else if (path === "/learning-plan") await view.renderLearningPlan($("main"), {
      link, profile, message,
      enqueue: enqueueEntries,
    });
    else if (path === "/topic-graph") view.renderTopicGraph($("main"), catalog);
    else if (path === "/metadata-audit") await view.renderMetadataAudit($("main"));
    else if (path === "/settings") await view.renderSettings($("main"), { message, player });
    else if (path === "/production") {
      production ||= new view.ProductionPanel({ catalog: () => catalog, link, button, message });
      await production.render($("main"));
    }
    else if (customReader && path === "/") {
      const custom = await loadPageModule(() => import("./custom-reader.mjs"), token);
      if (custom && token === renderToken) await custom.renderCustomReader($("main"), {navigate, message, refresh, player});
    } else browse();
    if (token !== renderToken) return;
    if (path.startsWith("/lectures/")) renderedLectureURL = path + location.search;
    const heading = $("main").querySelector("h1")?.textContent;
    document.title = (heading || "Library") + " · AI Lectures";
    if (heading && (path.startsWith("/lectures/") || /^\/(collections|courses)\//.test(path)))
      recordVisit({ path: location.pathname, title: heading, kind: path.startsWith("/lectures/") ? "lecture" : "collection" });
    updatePlaybackRoute().catch((error) => { if (token === renderToken) message(error.message); });
  } catch (e) {
    if (token === renderToken) message(e.message);
  }
}
function useCatalog(next, view) {
  if (!next || next === catalog) return;
  catalog = next;
  currentCatalogView = view;
  lectureIndex = new Map(next.lectures.map((row) => [row.id, row]));
}

async function loadCatalog(view) {
  if (view === navigationView) return navigationCatalog;
  if (!catalogDetails.has(view)) {
    const pending = (async () => {
      const details = await api("/api/library/catalog" + view, { cache: "default" });
      if (!sameContent(navigationCatalog, details)) await refresh();
      if (!sameContent(navigationCatalog, details)) throw Error("The library changed while loading. Open this page again to retry.");
      return details;
    })();
    catalogDetails.set(view, pending);
    if (catalogDetails.size > 8) {
      const oldest = [...catalogDetails.keys()].find(key => key !== fullView);
      catalogDetails.delete(oldest);
    }
    pending.catch(() => { if (catalogDetails.get(view) === pending) catalogDetails.delete(view); });
  }
  const details = await catalogDetails.get(view);
  if (!sameContent(navigationCatalog, details)) throw Error("The library changed while loading. Open this page again to retry.");
  // Loaded details stay valid across publications; audio facts come from
  // the current navigation rows.
  return mergeCatalog(navigationCatalog, details, view);
}

async function refresh(force = false) {
  const response = await fetch(
    workspaceURL("/api/library/catalog" + navigationView + (force ? "&refresh=1" : "")),
    {
      cache: force || catalogTag ? "no-store" : "default",
      headers: !force && catalogTag ? { "If-None-Match": catalogTag } : {},
    },
  );
  if (response.status === 304) return false;
  const next = await response.json();
  if (!response.ok)
    throw new Error(
      next.error || `Catalog request failed (${response.status})`,
    );
  catalogTag = response.headers.get("ETag");
  return adoptNavigation(next, catalogTag);
}
/**
 * Adopt a navigation catalog. Returns false (unchanged), "content" (authored
 * content changed: pages re-render) or { audio: ids } (only published audio
 * changed: loaded details are kept and indicators update in place).
 */
async function adoptNavigation(next, tag) {
  const previous = navigationCatalog;
  const errorsChanged = JSON.stringify(previous?.errors) !== JSON.stringify(next.errors);
  navigationCatalog = next;
  if (sameCatalog(previous, next) && !errorsChanged) return false;
  rememberCatalog(next, tag);
  if (previous && !errorsChanged && sameContent(previous, next)) {
    const view = currentCatalogView;
    const details = view === navigationView ? null : await catalogDetails.get(view)?.catch(() => null);
    if (view === navigationView || details) {
      if (navigationCatalog !== next) return false;  // A newer catalog arrived meanwhile.
      useCatalog(view === navigationView ? next : mergeCatalog(next, details, view), view);
      updatePlaybackRoute();
      return { audio: audioChanges(previous, next) };
    }
  }
  catalogDetails.clear();
  useCatalog(next, navigationView);
  updatePlaybackRoute();
  return "content";
}
// Keep the latest navigation catalog on this device for the next start.
// Publications can change it every few seconds, so writes are coalesced.
let rememberedCatalog = null, rememberTimer = null;
function rememberCatalog(next) {
  rememberedCatalog = next;
  rememberTimer ||= setTimeout(saveRememberedCatalog, 15000);
}
function saveRememberedCatalog() {
  clearTimeout(rememberTimer);
  rememberTimer = null;
  if (rememberedCatalog) saveCachedCatalog(workspacePrefix, rememberedCatalog);
  rememberedCatalog = null;
}
window.addEventListener("pagehide", saveRememberedCatalog);
document.addEventListener("visibilitychange", () => { if (document.hidden) saveRememberedCatalog(); });
const timing = (name) => performance.mark?.("library:" + name);

// Re-render the current page, restoring focus, text selection and scroll.
async function rerenderPreservingState() {
  const token = navigationToken;
  const destination = location.href;
  const active = document.activeElement;
  const selector = active?.id ? "#" + CSS.escape(active.id)
    : active?.matches(".library-search") ? ".library-search"
    : active?.hasAttribute("aria-label") ? `[aria-label="${CSS.escape(active.getAttribute("aria-label"))}"]`
    : active?.matches("summary") && active.parentElement.id ? `#${CSS.escape(active.parentElement.id)} > summary`
    : active?.matches("a[href]") ? `a[href="${CSS.escape(active.getAttribute("href"))}"]` : null;
  const selection = active?.matches("input[type=search], textarea") ? [active.selectionStart, active.selectionEnd] : null;
  const scroll = window.scrollY;
  const expanded = expandedSections($("main"));
  await render();
  if (token !== navigationToken || destination !== location.href) return;
  restoreSections($("main"), expanded);
  const restored = selector && document.querySelector(selector);
  restored?.focus({ preventScroll: true });
  if (restored && selection) restored.setSelectionRange(...selection);
  window.scrollTo(0, scroll);
  // Opening a section can fill nested ones from its toggle handler.
  await new Promise(resolve => setTimeout(resolve));
  if (token !== navigationToken || destination !== location.href) return;
  if (restoreSections($("main"), expanded)) window.scrollTo(0, scroll);
}
async function init() {
  if (customReader) {
    // Deliberately reload when crossing the storage boundary. Within the
    // workspace, keep the same persistent player and SPA navigation.
    const primary = document.querySelector(".primary-nav");
    primary.replaceChildren(
      el("a", {href: "/", text: "Library"}),
      el("a", {href: workspaceURL("/"), "data-nav": "", text: "Custom reader"}),
      el("a", {href: workspaceURL("/listening"), "data-nav": "", text: "History"}),
    );
    document.querySelector(".brand").removeAttribute("data-nav");
    document.querySelector("#library-menu nav").replaceChildren(
      link("Custom production", "/production"), el("a", {href: "/settings", text: "Shared voice settings"}));
    $("find-library").hidden = true;
    $("continue-course").checked = false;
  }
  // Render the usable library as early as possible: from the catalog kept on
  // this device (revalidated right after) or the first server response, with
  // this device's saved progress. Listener state synchronizes meanwhile.
  timing("init");
  progress = getStored("progress:" + contextKey(), {});
  const shownProgress = () => JSON.stringify(progress);
  let renderedProgress = shownProgress();
  const listenersSynced = loadListeners().then(() => null, (error) => error);
  const cached = await readCachedCatalog(workspacePrefix);
  let revalidation = null, startError = null;
  if (cached) {
    navigationCatalog = cached.catalog;
    useCatalog(cached.catalog, navigationView);
    timing("catalog-from-device");
    revalidation = refresh();
  } else {
    try { await refresh(); } catch (error) { startError = error; }
    timing("catalog-from-server");
    if (navigationCatalog) saveRememberedCatalog();
  }
  renderedProgress = shownProgress();
  await render();
  timing("first-render");
  if (startError) message(startError.message);
  if (location.hash) revealAnchor();
  if (revalidation) {
    try {
      const changed = await revalidation;
      timing("catalog-revalidated");
      if (changed === "content") await rerenderPreservingState();
      else if (changed?.audio) adoptAudioChanges(changed.audio);
    } catch (error) { message(error.message); }
  }
  listenersSynced.then(async (error) => {
    timing("listeners-synced");
    if (error) { message(error.message); return; }
    // Synchronized progress differs from this device's copy: refresh the
    // pages that show it, unless a lecture is already playing.
    const path = pagePath();
    if (shownProgress() === renderedProgress || (path.startsWith("/lectures/") && !$("audio").paused)) return;
    renderedProgress = shownProgress();
    if (path === "/" || path === "/listening" || path.startsWith("/lectures/") || /^\/(collections|courses)(\/|$)/.test(path))
      await rerenderPreservingState();
  });
  let polling = false;
  let pollWarning = null;
  async function poll() {
    if (polling || document.hidden) return;
    polling = true;
    try {
      const changed = await refresh();
      const path = pagePath();
      if (customReader && path === "/") {
        // Refresh the history only; never overwrite unsaved pasted text.
        await (await import("./custom-reader.mjs")).refreshCustomHistory($("main"));
      }
      if (changed && path === "/packs") refreshBulkAudioCounts($("main"));
      // Authored changes rebuild catalog pages at once; a publication updates
      // audio indicators and reconciles the view shortly after.
      if (catalogPage(path) && changed === "content") await rerenderPreservingState();
      else if (changed?.audio) adoptAudioChanges(changed.audio);
      if (
        changed &&
        path.startsWith("/lectures/") &&
        lectureAudio &&
        !new URLSearchParams(location.search).has("release")
      ) {
        const current = byId(lectureAudio.row.id);
        const notice = $("transcript-update");
        if (notice && current) notice.hidden = sameTranscript(lectureAudio.row, current);
        if (current) {
          const olderAudio = $("earlier-audio-notice");
          if (olderAudio) olderAudio.hidden = !current.earlier_audio_release;
          await lectureAudio.refreshPublished().catch(error => message(error.message));
        }
      }
      await production?.showJobs();
      await production?.refreshHealth();
      if ($("listening-queue"))
        await listeningQueue.render($("listening-queue"));
      if (playingQueueEntry) await updatePlaybackRoute();
      if (profile) {
        await reactions.load();
        await flushProgress();
        if (!getStored("pending:" + profile, []).length) {
          const selected = profile;
          const remote = await api("/api/listeners/" + selected + "/progress");
          if (profile === selected) {
            const merged = mergeSharedProgress(
              remote,
              getStored("progress:" + selected, {}),
              getStored("pending:" + selected, []),
            );
            const changed = JSON.stringify(merged) !== JSON.stringify(progress);
            progress = merged;
            persistProgress();
            if (changed && pagePath() === "/listening") render();
          }
        }
      }
      pollWarning = null;
      $("sync-warning").hidden = true;
    } catch (error) {
      const warning = String(error?.message || error);
      if (warning !== pollWarning) console.warn("Library synchronization failed", error);
      pollWarning = warning;
      const notice = $("sync-warning");
      notice.textContent = "Library synchronization failed. Displayed status may be outdated; retrying automatically.";
      notice.hidden = false;
    } finally { polling = false; }
  }
  if (catalog.capabilities?.fixed_catalog) {
    setInterval(() => { if (profile) poll(); }, 60000);
  } else setInterval(poll, catalog.capabilities?.playback_only ? 15000 : 4000);
  document.addEventListener("visibilitychange", poll);
  window.addEventListener("online", poll);
}
init();
