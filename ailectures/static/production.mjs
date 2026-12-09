import { healthView } from "./operational-health.mjs";
import { earlierTranscript, activeJob, preparationState, renderedRequestCoverage } from "./audio-status.mjs";
import { customReader, api, post, el, store, lectureURL } from "./api.mjs";
import { NarrationControls } from "./narration.mjs";
import { blockGrid, generationStatus } from "./audio-blocks.mjs";
import {AudioAuditControl} from "./audio-repair.mjs";
const $ = (id) => document.getElementById(id);
const title = (text) => el("h1", { text });
const description = (text) => el("p", { class: "intro", text });

export function partitionJobs(jobs) {
  const active = [],
    attention = [],
    history = [];
  for (const job of jobs) {
    if (activeJob(job)) active.push(job);
    else if (["ready", "cancelled", "replaced"].includes(job.state)) history.push(job);
    else attention.push(job);
  }
  const newest = (a, b) =>
    (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0) ||
    a.id.localeCompare(b.id);
  active.sort(
    (a, b) =>
      Number(b.state === "running") - Number(a.state === "running") ||
      (a.created_at || 0) - (b.created_at || 0) ||
      a.id.localeCompare(b.id),
  );
  attention.sort(newest);
  history.sort(newest);
  return { active, attention, history };
}

export class ProductionPanel {
  constructor(options) {
    Object.assign(this, options);
    this.cancelling = new Set();
    this.cancelErrors = new Map();
    this.recovering = new Set();
    this.recoveryErrors = new Map();
    this.recoveryStatus = "";
    this.cancellingAll = false;
    this.bulkStatus = "";
    this.historyOpen = false;
    this.historyLimit = 20;
    this.expandedHistory = new Set();
  }
  byId(id) {
    return this.catalog().lectures.find((row) => row.id === id);
  }
  async render(target) {
    const main = el("section");
    const setup = el("div");
    const audit = new AudioAuditControl({global: true, onQueued: () => this.showJobs()});
    this.root = main;
    target.replaceChildren(main);
    main.replaceChildren(
      title("Audio production"),
      description(
        "Prepared recordings play independently of TTS. Generate missing recordings when a configured backend is available.",
      ),
      setup, audit.root,
      el("section", { id: "jobs", class: "section" }),
      el("section", { id: "operational-health", class: "section" }),
    );
    const loadingJobs = this.showJobs().catch((error) => this.message(error.message));
    this.showHealth();
    const profiles = await api("/api/library/production?probe=0");
    if (!main.isConnected) return;
    audit.setScope({}, Boolean(profiles.tools_available));
    if (!profiles.profiles.length) {
      setup.append(
        el("div", {
          class: "notice",
          text:
            profiles.error ||
            "No TTS connection is configured in this installation. Installed audio and transcripts remain available.",
        }),
      );
      await loadingJobs;
      return;
    }
    const scope = el(
      "select",
      { "aria-label": "Preparation selection" },
      el("option", { value: "lecture", text: "Lecture" }),
      el("option", { value: "course", text: "Whole collection" }),
      el("option", { value: "library", text: "Whole library" }),
    );
    const lectures = el(
      "select",
      { "aria-label": "Lecture to prepare" },
      ...this.catalog()
        .lectures.filter((r) => r.kind === "audio")
        .map((r) => el("option", { value: r.id, text: r.title })),
    );
    const requestedLecture = new URLSearchParams(location.search).get(
      "lecture",
    );
    if (
      [...lectures.options].some((option) => option.value === requestedLecture)
    )
      lectures.value = requestedLecture;
    scope.onchange = () => {
      const rows =
        scope.value === "course"
          ? this.catalog().courses.filter((c) =>
              c.lectures.some((id) => this.byId(id)?.kind === "audio"),
            )
          : this.catalog().lectures.filter((r) => r.kind === "audio");
      lectures.replaceChildren(
        ...rows.map((row) => el("option", { value: row.id, text: row.title })),
      );
      lectures.disabled = scope.value === "library";
      $("prepare-audio").textContent =
        scope.value === "library"
          ? `Queue all ${this.catalog().lectures.filter((row) => row.kind === "audio").length} lectures`
          : scope.value === "course"
            ? "Queue whole collection"
            : "Cache whole lecture";
    };
    const narrator = new NarrationControls(profiles, {
      profileId: "production-profile",
      discover: true,
    });
    const form = el(
      "form",
      {},
      el(
        "div",
        { class: "filters" },
        el("label", {}, "Prepare", scope),
        el("label", {}, "Selection", lectures),
      ),
      narrator.root,
      el("button", {
        id: "prepare-audio",
        type: "submit",
        class: "primary",
        text: "Cache whole lecture",
        disabled: !profiles.tools_available,
      }),
    );
    form.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await post("/api/library/production/prepare", {
          ...(scope.value === "library"
            ? {
                lecture_ids: this.catalog()
                  .lectures.filter((row) => row.kind === "audio")
                  .map((row) => row.id),
              }
            : {
                [scope.value === "course" ? "course_id" : "lecture_id"]:
                  lectures.value,
              }),
          ...narrator.settings(),
        });
        await this.showJobs();
      } catch (error) {
        this.message(error.message);
      }
    };
    const registerId = el("input", {
      type: "text",
      "aria-label": "Voice ID to register",
    });
    const registerLabel = el("input", {
      type: "text",
      "aria-label": "Voice display name",
      maxlength: "80",
    });
    const registerMessage = el("p", { role: "status" });
    setup.append(...[
      form,
      profiles.schema === "voice-profiles-v1" ? el("a", { href: "/settings#voice-profiles", ...(!customReader ? { "data-nav": "" } : {}), text: "Create or edit a voice profile" }) : this.button("Refresh available voices", () =>
        narrator.loadVoices(true, narrator.settings().voice),
      ),
      profiles.schema === "voice-profiles-v1" ? null : el(
        "details",
        { class: "section" },
        el("summary", { text: "Register a server voice ID" }),
        description(
          "Register a voice already available on the selected speech server. Reference recordings stay on that server.",
        ),
        el(
          "div",
          { class: "filters" },
          el("label", {}, "Voice ID", registerId),
          el("label", {}, "Display name", registerLabel),
        ),
        this.button("Register voice", async () => {
          try {
            await post("/api/library/production/voices/register", {
              profile: narrator.profile.value,
              voice: registerId.value.trim(),
              label: registerLabel.value.trim() || registerId.value.trim(),
            });
            store(
              "production-voice:" + narrator.profile.value,
              registerId.value.trim(),
            );
            await narrator.loadVoices(false, registerId.value.trim());
            registerMessage.textContent = "Voice registered for this profile.";
          } catch (error) {
            registerMessage.textContent = error.message;
          }
        }),
        registerMessage,
      ),
    ].filter(Boolean));
    if (!profiles.tools_available)
      setup.append(
        el("p", {
          class: "notice",
          text: "Generation needs the production installation and FFmpeg tools. Playback remains available.",
        }),
      );
    await loadingJobs;
    if (location.hash === "#jobs")
      $("jobs")?.scrollIntoView({ block: "start" });
  }
  async showHealth() {
    const target = this.root?.isConnected && this.root.querySelector("#operational-health");
    // Failures are shown (with the last report marked stale), not swallowed.
    this.health ||= healthView();
    if (target) await this.health.refresh(target);
  }
  async refreshHealth() {
    await this.showHealth();
    const select =
      this.root?.isConnected && this.root.querySelector("#production-profile");
    if (!select) return;
    const data = await api("/api/library/production");
    if (!select.isConnected) return;
    for (const option of select.options) {
      const profile = data.profiles.find((p) => p.id === option.value);
      if (profile)
        option.textContent =
          profile.label + (profile.reachable === false ? " · unavailable" : "");
    }
    if ($("prepare-audio")) $("prepare-audio").disabled = !data.tools_available;
  }
  jobTitle(job) {
    return this.byId(job.lecture_id)?.title || job.title || job.lecture_id;
  }
  jobNarrator(job) {
    return `${job.profile} · ${job.voice || "configured voice"} · ${job.model || "configured model"} · ${job.speed || 1}× speech`;
  }
  earlierTranscript(job) {
    return Boolean(job.spoken_sha256 && earlierTranscript(this.byId(job.lecture_id), job));
  }
  jobCard(job) {
    const id = job.id;
    const inv = job.inventory || {};
    const coverage = renderedRequestCoverage(job);
    const earlier = this.earlierTranscript(job);
    const staleRepair = job.repair && !earlier && ["settings_changed", "superseded"].includes(job.state);
    const replacement = !staleRepair && ["ready", "cancelled", "failed", "settings_changed", "superseded"].includes(job.state) &&
      (earlier || ["settings_changed", "superseded"].includes(job.state));
    const retry = !replacement && ["failed", "cancelled"].includes(job.state);
    const action = replacement ? "reprepare" : "retry";
    const actionLabel = replacement
      ? job.requested_blocks != null ? "Prepare whole current lecture"
        : earlier ? "Prepare current transcript" : "Prepare with current settings"
      : "Retry preparation";
    return el(
      "article",
      { class: "card", "data-job": id },
      el(
        "h3",
        {},
        this.link(this.jobTitle(job), lectureURL(job.lecture_id) + (job.variant ? "?" + new URLSearchParams({narrator: job.variant}) : "")),
      ),
      el("p", {
        text: (job.repair ? "Clip repair · " : "") + this.jobNarrator(job),
      }),
      earlier ? el("p", { class: "notice", text: "This job used an earlier transcript." }) : null,
      el("p", {
        class: "muted",
        text: job.requested_blocks
          ? job.requested_blocks.length === 1
            ? `Block ${job.requested_blocks[0] + 1} requested`
            : `${job.requested_blocks.length} audio blocks requested`
          : "Whole lecture requested",
      }),
      el("p", {
        text: job.published
          ? `Request published · ${coverage.ready} / ${coverage.total || "?"} ${coverage.label} rendered at completion`
          : `${preparationState(job)} · ${coverage.ready} / ${coverage.total || "?"} ${coverage.label} rendered (last observed)`,
      }),
      el("progress", {
        value: coverage.ready,
        max: Math.max(1, coverage.total),
        "aria-label": "Prepared passages",
      }),
      job.error ? el("p", { class: "notice", text: job.error }) : null,
      this.cancelErrors.has(id)
        ? el("p", {
            class: "notice",
            role: "status",
            text: this.cancelErrors.get(id),
          })
        : null,
      !activeJob(job) && inv.states?.length && job.state !== "ready" ? el("p", {
        class: "muted", text: "Last observed block states (not live):",
      }) : null,
      blockGrid(inv.states || []),
      ...(["queued", "running"].includes(job.state)
        ? inv.queue || []
        : []
      ).map((item) =>
        el(
          "div",
          { class: "generation-item" },
          el("p", {
            text: `Block ${item.page + 1} · ${item.kind} · ${generationStatus(item)}`,
          }),
        ),
      ),
      job.state === "replaced" ? el("p", { class: "muted", text: "A replacement request was accepted. This request is retained as history." }) : null,
      replacement ? el("p", {
        class: "muted",
        text: "Prepare the whole current lecture using this narrator's current settings. Reusable cached audio is kept.",
      }) : null,
      this.recoveryErrors.has(id) ? el("p", {
        class: "notice", role: "alert", text: this.recoveryErrors.get(id),
      }) : null,
      replacement || retry ? el("button", {
        type: "button", class: "primary", "data-recover-job": id,
        "data-recover-label": actionLabel,
        disabled: this.recovering.has(id),
        text: this.recovering.has(id) ? "Queueing…" : actionLabel,
        onclick: () => this.recoverJob(id, action),
      }) : null,
      replacement ? this.link("Choose different preparation settings", "/production?lecture=" + encodeURIComponent(job.lecture_id)) : null,
      staleRepair ? this.link("Reopen recording and select clips again", lectureURL(job.lecture_id) + "?" + new URLSearchParams({narrator: job.variant})) : null,
      ["queued", "running"].includes(job.state)
        ? el("button", {
            type: "button",
            "data-cancel-job": id,
            disabled: this.cancellingAll || this.cancelling.has(id),
            text: this.cancelling.has(id)
              ? "Stopping…"
              : "Cancel this lecture's generation",
            onclick: () => this.cancelJob(id),
          })
        : null,
      el(
        "details",
        {},
        el("summary", { text: "Queue and preparation details" }),
        el("pre", { text: JSON.stringify(inv, null, 2) }),
      ),
    );
  }
  historyEntry(job) {
    const entry = el("details", {
      class: "job-history-entry",
      "data-history-job": job.id,
      open: this.expandedHistory.has(job.id),
    });
    const timestamp = job.updated_at || job.created_at;
    const when = timestamp
      ? el("time", {
          datetime: new Date(timestamp * 1000).toISOString(),
          text: new Date(timestamp * 1000).toLocaleString(),
        })
      : null;
    entry.append(
      el(
        "summary",
        {},
        el("strong", { text: this.jobTitle(job) }),
        el("span", {
          class: "muted",
          text: `${this.jobNarrator(job)} · ${job.state === "ready" ? "Completed" : job.state === "replaced" ? "Replaced" : "Cancelled"}${this.earlierTranscript(job) ? " · Earlier transcript" : ""}`,
        }),
        when,
      ),
    );
    const expand = () => {
      if (entry.open && !entry.querySelector("article"))
        entry.append(this.jobCard(job));
    };
    entry.addEventListener("toggle", () => {
      if (!entry.isConnected) return;
      if (entry.open) this.expandedHistory.add(job.id);
      else this.expandedHistory.delete(job.id);
      expand();
    });
    expand();
    return entry;
  }
  // jobs: unfinished jobs; finished: { rows, total } (only the page in view).
  drawJobs(target, jobs, finished = null) {
    const partitioned = partitionJobs(jobs);
    const { active, attention } = partitioned;
    const history = finished ? finished.rows : partitioned.history;
    const historyTotal = finished ? finished.total : history.length;
    target.replaceChildren(
      el("h2", { text: "Preparation jobs" }),
      el("div", { class: "actions" },
        el("p", {
          class: "muted",
          text: `${active.length} active · ${attention.length} need attention · ${historyTotal} finished`,
        }),
        active.length ? el("button", {
          type: "button",
          "data-cancel-all": "",
          disabled: this.cancellingAll,
          text: this.cancellingAll ? "Cancelling preparations…" : "Cancel all preparation jobs",
          onclick: () => this.cancelAll(),
        }) : null,
      ),
      el("p", { role: "status", "data-cancel-status": "", text: this.bulkStatus }),
      el("p", { role: "status", "data-recovery-status": "", text: this.recoveryStatus }),
      active.length
        ? el(
            "div",
            { class: "grid", "data-active-jobs": "" },
            ...active.map((job) => this.jobCard(job)),
          )
        : el("p", { text: "No preparations are queued or running." }),
    );
    if (attention.length)
      target.append(
        el(
          "section",
          { "data-attention-jobs": "" },
          el("h3", { text: "Needs attention" }),
          el("div", { class: "grid" }, ...attention.map((job) => this.jobCard(job))),
        ),
      );
    if (!historyTotal) return;
    const finishedJobs = el("details", {
      class: "section",
      "data-job-history": "",
      open: this.historyOpen,
    });
    finishedJobs.append(el("summary", { text: `Finished history (${historyTotal})` }));
    const entries = el("div");
    // History is fetched only while open, one page at a time (see showJobs).
    const loaded = Math.min(historyTotal, this.historyLimit);
    const showHistory = () => {
      if (finished && (this.historyRequested || 0) < loaded) {
        entries.replaceChildren(el("p", { class: "muted", text: "Loading finished jobs…" }));
        this.showJobs().catch((error) => this.message(error.message));
        return;
      }
      entries.replaceChildren(
        ...history.slice(0, this.historyLimit).map((job) => this.historyEntry(job)),
      );
      if (historyTotal > this.historyLimit)
        entries.append(
          this.button("Show more finished jobs", () => {
            this.historyLimit += 20;
            showHistory();
          }),
        );
    };
    finishedJobs.addEventListener("toggle", () => {
      if (!finishedJobs.isConnected) return;
      this.historyOpen = finishedJobs.open;
      if (finishedJobs.open) showHistory();
    });
    finishedJobs.append(entries);
    if (this.historyOpen) showHistory();
    target.append(finishedJobs);
  }
  async showJobs() {
    const target = this.root?.isConnected && this.root.querySelector("#jobs");
    if (!target) return;
    const token = (this.jobsToken = (this.jobsToken || 0) + 1);
    // Unfinished jobs every poll; finished history only while it is open.
    const requested = this.historyOpen ? this.historyLimit : 0;
    const data = await api("/api/library/production/jobs?" + new URLSearchParams({
      scope: "current", history: requested }));
    const jobs = data.jobs;
    const finished = data.history ? { rows: data.history, total: data.history_total } : null;
    if (!target.isConnected || token !== this.jobsToken) return;
    this.historyRequested = requested;
    // Unchanged polls leave open details, keyboard focus, and scroll intact.
    const signature = JSON.stringify([
      jobs, finished,
      [...this.cancelling],
      [...this.cancelErrors],
      [...this.recovering],
      [...this.recoveryErrors],
      this.cancellingAll,
      jobs.filter((job) => this.earlierTranscript(job)).map((job) => job.id),
    ]);
    if (this.jobsTarget === target && this.jobsSignature === signature) return;
    this.drawJobs(target, jobs, finished);
    this.jobsTarget = target;
    this.jobsSignature = signature;
  }
  syncRecoveryControls() {
    for (const button of this.root?.querySelectorAll("[data-recover-job]") || []) {
      const pending = this.recovering.has(button.dataset.recoverJob);
      button.disabled = pending;
      button.textContent = pending ? "Queueing…" : button.dataset.recoverLabel;
    }
  }
  async recoverJob(id, action) {
    if (this.recovering.has(id)) return;
    this.recovering.add(id);
    this.recoveryErrors.delete(id);
    this.syncRecoveryControls();
    try {
      const job = await post("/api/library/production/jobs/" + id + "/" + action, {});
      this.recoveryStatus = `${this.jobTitle(job)}: preparation ${preparationState(job)}.`;
    } catch (error) {
      this.recoveryErrors.set(id, "Could not queue preparation: " + error.message);
      this.recoveryStatus = "Could not queue preparation: " + error.message;
    } finally {
      const status = this.root?.querySelector("[data-recovery-status]");
      if (status) status.textContent = this.recoveryStatus;
      this.recovering.delete(id);
      this.syncRecoveryControls();
      await this.showJobs().catch(error => this.message(error.message));
    }
  }
  setBulkStatus(text) {
    this.bulkStatus = text;
    const status = this.root?.querySelector("[data-cancel-status]");
    if (status) status.textContent = text;
  }
  syncCancellationControls() {
    const bulk = this.root?.querySelector("[data-cancel-all]");
    if (bulk) {
      bulk.disabled = this.cancellingAll;
      bulk.textContent = this.cancellingAll ? "Cancelling preparations…" : "Cancel all preparation jobs";
    }
    for (const button of this.root?.querySelectorAll("[data-cancel-job]") || []) {
      const stopping = this.cancelling.has(button.dataset.cancelJob);
      button.disabled = this.cancellingAll || stopping;
      button.textContent = stopping ? "Stopping…" : "Cancel this lecture's generation";
    }
  }
  async cancelAll() {
    if (this.cancellingAll || !globalThis.confirm("Cancel all queued and running preparation jobs? Completed recordings and cached audio will be kept.")) return;
    this.cancellingAll = true;
    this.syncCancellationControls();
    this.setBulkStatus("Cancelling queued and running preparations…");
    try {
      const { cancelled } = await api("/api/library/production/jobs", { method: "DELETE" });
      this.setBulkStatus(cancelled
        ? `${cancelled} ${cancelled === 1 ? "preparation" : "preparations"} cancelled.`
        : "No queued or running preparations to cancel.");
    } catch (error) {
      this.setBulkStatus("Could not cancel preparations: " + error.message);
    } finally {
      this.cancellingAll = false;
      this.syncCancellationControls();
      await this.showJobs().catch((error) => this.message(error.message));
    }
  }
  async cancelJob(id) {
    if (this.cancellingAll || this.cancelling.has(id)) return;
    this.cancelling.add(id);
    this.cancelErrors.delete(id);
    this.syncCancellationControls();
    try {
      await api("/api/library/production/jobs/" + id, { method: "DELETE" });
    } catch (error) {
      this.cancelErrors.set(id, "Could not stop generation: " + error.message);
      this.message(error.message);
    } finally {
      this.cancelling.delete(id);
      this.syncCancellationControls();
      await this.showJobs();
    }
  }
}
