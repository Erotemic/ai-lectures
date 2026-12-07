import { api, post, el, getStored, store } from "./api.mjs";
import { timeAtWord } from "./transcript.mjs";
import {AudioAuditControl, canRepair, repairBlocks} from "./audio-repair.mjs";
import { sameTranscript, earlierTranscript, activeJob, terminalJob, currentRecordings,
  matchesJob, selectJob, preparationState, renderedRequestCoverage } from "./audio-status.mjs";
import {
  blockGrid,
  recordingStates,
  generationStatus,
} from "./audio-blocks.mjs";

// The block grid may show live cache observations, but only installed segments
// count toward published audio. A terminal job is not a current cache probe.
export function narratorInventory(choice, row, jobs, pages) {
  const recording = currentRecordings(row).find(r => r.id === choice?.recording_id);
  const job = selectJob(row, jobs, choice);
  pages = recording?.pages || choice?.pages || pages || [];
  const published = recording ? recordingStates(recording) : pages.map(() => "missing");
  const states = published.slice();
  if (activeJob(job) && job.inventory?.states?.length === states.length)
    for (let index = 0; index < states.length; index++)
      if (states[index] !== "ready") states[index] = job.inventory.states[index];
  return { states, published, job, recording };
}

export function inventoryLabel({states, published, job, recording}) {
  const count = values => values.filter(state => state === "ready").length;
  return `${count(published)}/${published.length} published` +
    (recording?.complete ? " · complete" : "") +
    (activeJob(job) ? ` · ${preparationState(job)} (${count(states)}/${states.length} available or rendered)` : "");
}

export function voiceGroups(choices, row, jobs, pages, selected) {
  const groups = [
    { label: "Audio available", choices: [] },
    { label: "Generating", choices: [] },
    { label: "Generate another voice", choices: [] },
  ];
  for (const choice of choices) {
    const { states, job } = narratorInventory(choice, row, jobs, pages);
    const generating = activeJob(job);
    if (choice.quick_select === false && choice.key !== selected && !generating) continue;
    if (generating)
      groups[1].choices.push(choice);
    else if (states.includes("ready")) groups[0].choices.push(choice);
    else if (choice.quick_select || choice.profile_default || choice.key === selected)
      groups[2].choices.push(choice);
  }
  return groups.filter((group) => group.choices.length);
}

export function lectureGenerations(
  jobs,
  lectureId,
  recentlyStopped = new Set(),
) {
  return jobs.filter(
    (job) =>
      job.lecture_id === lectureId &&
      (["queued", "running", "failed", "settings_changed", "superseded"].includes(
        job.state,
      ) ||
        recentlyStopped.has(job.id)),
  );
}

export function resumeTarget(row, progress, pages) {
  if (
    progress?.spoken_sha256 !== row.spoken_sha256 ||
    !Number.isFinite(progress?.anchor_word)
  )
    return null;
  let remaining = progress.anchor_word;
  for (let index = 0; index < pages.length; index++) {
    const words = pages[index].trim().split(/\s+/).length;
    if (remaining < words || index === pages.length - 1)
      return {
        index,
        seconds: timeAtWord(pages[index], null, Math.min(remaining, words)),
      };
    remaining -= words;
  }
  return null;
}

export function blockWindow(index, total, ahead = 0) {
  const count = Math.max(0, Math.min(8, Math.floor(Number(ahead) || 0)));
  return Array.from(
    { length: Math.max(0, Math.min(total - index, count + 1)) },
    (_, offset) => index + offset,
  );
}

export function coversBlocks(job, blocks) {
  return Boolean(
    job &&
    activeJob(job) &&
    (job.requested_blocks === null ||
      blocks.every((block) => job.requested_blocks?.includes(block))),
  );
}

export function preferredNarrator(
  choices,
  data,
  { remembered, recordingId, profile, voice, targetVariant } = {},
) {
  const rememberedChoice = choices.find((choice) => choice.key === remembered || choice.aliases?.includes(remembered));
  return (
    (targetVariant && choices.find(choice => choice.variant === targetVariant || choice.key === targetVariant || choice.key === "recording:" + targetVariant)) ||
    choices.find(
      (choice) => choice.recording_id && choice.recording_id === recordingId,
    ) ||
    (rememberedChoice?.recording_id ? rememberedChoice : null) ||
    choices.find((choice) => choice.recording_complete) ||
    choices.find((choice) => choice.recording_id) ||
    rememberedChoice ||
    choices.find((choice) => choice.server_default) ||
    choices.find(
      (choice) =>
        choice.profile === data.preferred_profile && choice.profile_default,
    ) ||
    choices.find(
      (choice) =>
        profile &&
        choice.profile === profile &&
        (!voice || choice.voice === voice),
    ) ||
    choices.find(
      (choice) =>
        choice.profile === data.default_profile && choice.profile_default,
    ) ||
    choices[0]
  );
}

// One selection owns playback, missing-block requests, and whole-lecture caching.
export class LectureAudio {
  constructor({
    row,
    player,
    progress,
    onChange,
    onActivate,
    message,
    archived = false,
    active = () => true,
    course = null,
    targetVariant = null,
    historical = false,
    preservePlayback = false,
  }) {
    Object.assign(this, { row, player, progress, onChange, onActivate, message, archived, active, course, targetVariant, historical, preservePlayback });
    this.jobs = [];
    this.recentlyStopped = new Set();
    this.stopping = new Set();
    this.epoch = 0;
    this.root = el("section", { class: "preparation-panel section" });
    this.select = el("select", { "aria-label": "Voice", disabled: true });
    this.status = el("p", {
      class: "muted",
      role: "status",
      "aria-live": "polite",
    });
    this.blocks = el("div");
    this.repairSelect = el("select", {"aria-label": "Published clip to regenerate"});
    this.repairStatus = el("p", {role: "status", class: "muted"});
    this.repairButton = el("button", {type: "button", text: "Regenerate selected clip", onclick: () => this.regenerateClip()});
    this.repairPlay = el("button", {type: "button", text: "Play selected published clip", onclick: () => {
      const index = Number(this.repairSelect.value);
      if (this.inventory.recording?.segments.some(s => s.index === index)) {
        this.choose(false, true);
        this.playPublishedBlock(index, 0);
      }
    }});
    this.repairControls = el("div", {class: "actions", hidden: true},
      el("label", {}, "Published clip", this.repairSelect), this.repairButton, this.repairPlay, this.repairStatus);
    this.audioAudit = new AudioAuditControl({onQueued: () => this.poll()});
    this.generations = el("section", {
      "aria-label": "Generation for this lecture",
    });
    this.moreSearch = el("input", {
      type: "search",
      placeholder: "Search voice or profile",
      "aria-label": "Find a voice",
    });
    this.moreSelect = el("select", { size: "6", "aria-label": "All voices" });
    this.more = el(
      "details",
      { hidden: true },
      el("summary", { text: "More voices" }),
      el("p", {
        class: "muted",
        text: "Browse the full voice catalog. Use a voice to select it for both playback and generation.",
      }),
      this.moreSearch,
      this.moreSelect,
      el("button", {
        type: "button",
        text: "Use this voice",
        onclick: () => {
          if (!this.moreSelect.value) return;
          this.voiceOptions(this.moreSelect.value);
          this.select.value = this.moreSelect.value;
          this.choose();
          this.more.open = false;
        },
      }),
    );
    this.moreSearch.oninput = () => this.catalogOptions();
    this.more.ontoggle = () => {
      if (this.more.open) this.catalogOptions();
    };
    this.playButton = el("button", {
      type: "button",
      class: "primary",
      disabled: true,
      text: progress ? "Resume" : "Play",
      onclick: () => this.togglePlayback(),
    });
    this.cache = el("button", {
      type: "button",
      disabled: true,
      text: "Cache whole lecture",
      onclick: () => this.prepare(false),
    });
    this.generationNotice = el("p", {class:"muted", role:"status", hidden:true});
    this.clearCache = el("button", {
      type: "button", text: "Clear this voice’s cache", disabled: true,
      onclick: () => this.clearVoiceCache(),
    });
    this.stop = el("button", {
      type: "button",
      text: "Stop generation",
      disabled: true,
      onclick: () => this.cancel(),
    });
    this.speed = el(
      "select",
      { "aria-label": "Speech generation speed" },
      ...[0.75, 0.9, 1, 1.1, 1.25, 1.5].map((value) =>
        el("option", { value, text: value + "×" }),
      ),
    );
    this.speed.value = String(getStored("speech-speed", 1));
    this.continueBlocks = el("input", {
      type: "checkbox",
      "aria-label": "Continue to next blocks",
    });
    this.continueBlocks.checked = getStored("continue-blocks", true);
    this.ahead = el("input", {
      type: "number",
      min: "0",
      max: "8",
      step: "1",
      "aria-label": "Blocks ahead",
    });
    this.ahead.value = String(getStored("blocks-ahead", 2));
    this.ahead.disabled = !this.continueBlocks.checked;
    this.status.textContent = "Loading voices…";
    this.continueBlocks.onchange = () => {
      store("continue-blocks", this.continueBlocks.checked);
      this.ahead.disabled = !this.continueBlocks.checked;
      if (!this.player.audio.paused) this.queueAhead(this.player.index);
    };
    this.ahead.onchange = () => {
      this.ahead.value = String(
        Math.max(0, Math.min(8, Math.floor(Number(this.ahead.value) || 0))),
      );
      store("blocks-ahead", Number(this.ahead.value));
      if (!this.player.audio.paused) this.queueAhead(this.player.index);
    };
    this.generationQueueLink = el("a", { href: "/production#jobs", "data-nav": "", text: "View generation queue" });
    this.speechSettings = el("details", {}, el("summary", { text: "Speech settings" }),
        el("label", {}, "Generation speed", this.speed),
        el("p", { class: "muted", text: "Changing generation speed selects a separate recording. Playback speed is available in the player below." }));
    this.audioSummary = el("summary", { text: "Audio blocks & generation" });
    this.advanced = el("details", { class: "audio-tools" },
      this.audioSummary,
      this.cache, this.stop, this.clearCache,
      this.generationQueueLink,
      el("div", { class: "filters" },
        el("label", { class: "check" }, this.continueBlocks, "Continue to next blocks"),
        el("label", {}, "Blocks ahead", this.ahead)),
      el("p", { class: "muted", text: "Continuous playback and two blocks ahead are on by default. Turn off continuation to study one passage. Lookahead generates missing upcoming blocks; prepared audio is reused." }),
      this.generations, this.blocks, this.repairControls, this.audioAudit.root,
      this.speechSettings,
    );
    this.voiceLabelText = document.createTextNode("Voice for playback and generation");
    this.root.append(
      el(
        "div",
        { class: "lecture-audio-main" },
        this.playButton,
        el("label", {}, this.voiceLabelText, this.select),
      ),
      this.generationNotice,
      this.status,
      this.more,
      this.advanced,
    );
    this.select.onchange = () => this.choose();
    this.speed.onchange = async () => {
      const epoch = ++this.epoch;
      this.pending = null;
      if (this.player.lectureController === this) this.player.audio.pause();
      store("speech-speed", Number(this.speed.value));
      try {
        await this.loadOptions();
        if (epoch === this.epoch) this.choose();
      } catch (error) {
        this.showError(error);
      }
    };
    this.ready = this.initialize();
  }
  async loadOptions() {
    const selected = this.select.value;
    this.data = await api(
      "/api/library/production/narrators?" +
        new URLSearchParams({
          lecture_id: this.row.id,
          release: this.row.origin.release,
          speed: this.speed.value,
        }),
    );
    this.choices = this.data.choices;
    this.pages = this.data.pages;
    this.voiceSignature = null;
    this.select.replaceChildren(
      ...this.choices.map((choice) => el("option", { value: choice.key })),
    );
    if (this.choices.some((choice) => choice.key === selected))
      this.select.value = selected;
  }
  preparedOptions() {
    this.data = { tools_available: false };
    this.pages = this.row.recordings[0]?.pages || [this.row.transcript];
    this.choices = this.row.recordings.map((r, index) => ({ key: "recording:" + r.variant,
      label: r.label || r.variant, recording_id: r.id, recording_complete: r.complete, pages: r.pages,
      ...this.row.prepared_narrators?.[index] }));
    this.select.replaceChildren(...this.choices.map((c) => el("option", { value: c.key })));
  }
  initialize() {
    if (this.archived || this.row?.prepared_narrators || this.row?.recordings?.some((recording) => recording.segments.length)) {
      this.preparedOptions();
      this.select.value = preferredNarrator(this.choices, this.data, {
        remembered: getStored("narrator-choice"), recordingId: this.progress?.recording_id, targetVariant: this.targetVariant,
      })?.key || "";
      this.choose(false);
      // Prepared playback must not wait for profile or generation discovery.
      if (!this.archived && !this.row?.prepared_narrators) {
        this.optionsReady = this.initializeOptions();
        this.optionsReady.catch((error) => this.showError(error));
      }
      return Promise.resolve();
    }
    return this.initializeOptions();
  }
  async initializeOptions() {
    const jobs = api(this.jobsURL()).catch((error) => {
      this.queueError = error.message;
      return { jobs: [] };
    });
    try {
      await this.loadOptions();
    } catch (error) {
      this.preparedOptions();
      this.initialError = error.message;
    }
    if (this.disposed || !this.active()) return;
    const remembered = getStored("narrator-choice");
    const profile = getStored("production-profile");
    const voice = getStored("production-voice:" + profile);
    const preferred = preferredNarrator(this.choices, this.data, {
      remembered,
      targetVariant: this.targetVariant,
      profile,
      voice,
      recordingId:
        this.player.row?.id === this.row.id
          ? this.player.recording?.id
          : this.progress?.recording_id,
    });
    this.select.value = preferred?.key || "";
    this.choose(false);
    jobs.then((result) => {
      if (this.disposed || !this.active()) return;
      this.jobs = result.jobs;
      this.render();
    });
    this.timer = setInterval(() => {
      if (
        this.disposed ||
        (!this.root.isConnected &&
          this.player.requestMissing !== this.missingHandler)
      ) {
        clearInterval(this.timer);
        return;
      }
      if (!this.pending && (document.hidden || !this.root.isConnected ||
          Date.now() - (this.lastPoll || 0) < 10000)) return;
      this.poll().catch((error) => this.showError(error));
    }, 1500);
  }
  get choice() {
    return this.choices.find((choice) => choice.key === this.select.value);
  }
  jobsURL() {
    return (
      "/api/library/production/jobs?" +
      new URLSearchParams({ lecture_id: this.row.id })
    );
  }
  get inventory() {
    return narratorInventory(this.choice, this.row, this.jobs, this.pages);
  }
  checkGenerationHealth() {
    const backend = this.choice?.backend_id;
    if (!backend) return;
    this.backendHealth ||= new Map();
    const previous = this.backendHealth.get(backend);
    if (previous && Date.now() - previous.checked < 10000) return;
    this.backendHealth.set(backend, { ...previous, checked: Date.now() });
    api(`/api/library/voice-profiles/backends/${encodeURIComponent(backend)}/health`).then((result) => {
      this.backendHealth.set(backend, { reachable: result.reachable, checked: Date.now() });
      if (!this.disposed && this.choice?.backend_id === backend && this.active()) this.render();
    }).catch(() => {});
  }
  choose(remember = true, activate = false) {
    this.pages = this.row.recordings.find((r) => r.id === this.choice?.recording_id)?.pages || this.choice?.pages || this.data?.pages || this.pages;
    const selectedBlock =
      this.pending?.index ??
      (this.player.row?.id === this.row.id ? this.player.index : null);
    this.epoch++;
    this.submitting = false;
    this.pending = null;
    const choice = this.choice;
    if (remember && choice) {
      store("narrator-choice", choice.key);
      if (choice.profile) {
        store("production-profile", choice.profile);
        store("production-voice:" + choice.profile, choice.voice);
      }
    }
    // Browsing a different lecture or revision leaves the player in place
    // until the listener explicitly plays the displayed version.
    const different = this.player.row && (this.player.row.id !== this.row.id ||
      this.player.row.revision !== this.row.revision ||
      (!remember && this.player.audio?.paused === false &&
        this.player.recording?.id !== choice?.recording_id));
    if ((different && this.player.revealed !== false || this.preservePlayback && this.player.recording && !remember) && !activate) {
      this.resume ||= this.progress;
      this.target = resumeTarget(this.row, this.resume, this.pages);
      this.onChange?.();
      this.render();
      return;
    }
    const position =
      this.player.row?.id === this.row.id && this.player.row.spoken_sha256 === this.row.spoken_sha256
        ? this.player.position() : null;
    this.resume = position || this.resume || this.progress;
    if (this.player.lectureController !== this) {
      this.player.lectureController?.dispose();
      this.player.lectureController = this;
      this.onActivate?.();
    }
    if (activate || remember || this.player.audio?.paused !== false ||
        this.player.row?.id !== this.row.id || this.player.recording?.id !== choice?.recording_id)
      this.player.open(this.row, remember ? null : this.resume,
        choice?.recording_id || false, this.course);
    if (this.continueBlocks) {
      this.continueBlocks.checked = getStored("continue-blocks", true);
      if (this.ahead) this.ahead.disabled = !this.continueBlocks.checked;
    }
    this.target = !this.player.recording
      ? resumeTarget(this.row, this.resume, this.pages)
      : null;
    if (this.target) this.player.index = this.target.index;
    if (remember && selectedBlock !== null) {
      const index = Math.min(
        selectedBlock,
        (this.player.recording?.pages || this.pages).length - 1,
      );
      this.player.index = index;
      this.target = { index, seconds: 0 };
      if (this.player.recording) this.player.load(index, 0, false);
    }
    this.missingHandler = (index, seconds) => this.require(index, seconds);
    this.player.requestMissing = this.missingHandler;
    this.player.continueBlocks = () => this.continueBlocks.checked;
    this.player.onBlockPlay = (index) => this.queueAhead(index);
    this.onChange?.();
    this.render();
    this.checkGenerationHealth();
  }
  render() {
    this.jobsSignature = JSON.stringify(this.jobs);
    this.voiceOptions();
    const canGenerate = Boolean(!this.transcriptChanged && this.data.tools_available && this.choice?.profile && this.choice.available !== false);
    const savedProfiles = this.data.schema === "voice-profiles-v1";
    this.select.setAttribute("aria-label", savedProfiles ? "Voice profile" : "Voice");
    this.more.querySelector("summary").textContent = savedProfiles ? "More profiles and recordings" : "More voices";
    this.moreSelect.setAttribute("aria-label", savedProfiles ? "All profiles and recordings" : "All voices");
    this.clearCache.textContent = savedProfiles ? "Clear this profile’s cache" : "Clear this voice’s cache";
    this.audioSummary.textContent = this.data.tools_available ? "Audio blocks & generation" : "Audio blocks";
    this.voiceLabelText.textContent = savedProfiles ? "Voice profile for playback and generation" : this.data.tools_available ? "Voice for playback and generation" : "Voice for playback";
    const generationTarget = this.choices.find(c => c.profile && c.available !== false && c.server_default) || this.choices.find(c => c.profile && c.available !== false);
    this.cache.hidden = !this.data.tools_available || !generationTarget;
    this.clearCache.hidden = this.stop.hidden = !canGenerate;
    const useChoice = key => {this.voiceOptions(key);this.select.value=key;this.choose();};
    this.generationNotice.replaceChildren();
    if (this.transcriptChanged) this.generationNotice.append("A newer spoken transcript is available. Open it before generating or clearing audio. ");
    const repairs = this.jobs.filter(job => job.repair && sameTranscript(this.row, job) && activeJob(job));
    if (repairs.length) this.generationNotice.append(`${repairs.length} clip repair ${repairs.length === 1 ? "is" : "jobs are"} active. Published audio remains available until replacement. `);
    const otherJobs = this.jobs.filter(job => !job.repair && job.lecture_id === this.row.id && sameTranscript(this.row, job) && activeJob(job) && !matchesJob(this.row, job, this.choice));
    if (otherJobs.length) this.generationNotice.append(`${otherJobs.length} other generation ${otherJobs.length === 1 ? "job is" : "jobs are"} active for this transcript. The block counts below describe only the selected voice. `);
    if (this.targetVariant && !this.choices.some(c => c.variant === this.targetVariant || c.key === "recording:" + this.targetVariant))
      this.generationNotice.append("The linked job's exact narration recipe is not selectable here. Its status is listed below. ");
    if (this.backendHealth?.get(this.choice?.backend_id)?.reachable === false)
      this.generationNotice.append("The speech service is unreachable. Existing audio remains playable; missing blocks cannot be generated until it returns. ");
    if (this.choice?.recording_id && (this.choice.warning || this.initialError || this.queueError))
      this.generationNotice.append((this.choice.warning || "Generation information is unavailable. Existing audio remains playable.") + " ");
    if (!this.transcriptChanged && this.data.tools_available && !canGenerate && generationTarget) {
      this.generationNotice.append("This saved recording remains playable. Select a current voice profile to cache new audio. ",
        el("button", {type:"button", text:"Use " + generationTarget.label, onclick:()=>useChoice(generationTarget.key)}));
    } else if (canGenerate && !this.choice?.recording_id && this.row.recordings.some(r=>r.segments.length)) {
      const prepared=this.choices.find(c=>c.recording_complete)||this.choices.find(c=>c.recording_id);
      this.generationNotice.append(...["No recording is published for this profile revision yet. Other prepared recordings are available. ",
        prepared ? el("button", {type:"button",text:"Use available recording",onclick:()=>useChoice(prepared.key)}):null].filter(Boolean));
    }
    this.generationNotice.hidden = !this.generationNotice.childNodes.length;
    this.clearCache.disabled = !canGenerate || this.submitting || this.clearing;
    this.generations.hidden = this.archived || (!this.data.tools_available && !this.jobs.length && !this.queueError);
    this.generationQueueLink.hidden = this.generations.hidden;
    this.speechSettings.hidden = !canGenerate || savedProfiles;
    for (const option of this.select.options) {
      const choice = this.choices.find((c) => c.key === option.value);
      const inventory = narratorInventory(choice, this.row, this.jobs, this.pages);
      option.textContent = `${choice.label} · ${inventoryLabel(inventory)}`;
    }
    const inventory = this.inventory;
    const { states, job } = inventory;
    this.playButton.disabled = !this.choice || (!canGenerate && !this.choice.recording_id);
    const wholeLectureActive =
      ["queued", "running"].includes(job?.state) &&
      job.requested_blocks === null;
    this.cache.textContent = wholeLectureActive
      ? "Caching whole lecture…"
      : "Cache whole lecture";
    this.cache.title = wholeLectureActive
      ? "This voice is already queued for whole-lecture preparation. See its progress below."
      : "Generate missing blocks for the selected voice; reuse existing audio.";
    this.cache.disabled =
      !canGenerate ||
      !this.data.tools_available ||
      this.submitting || this.clearing ||
      wholeLectureActive;
    this.stop.disabled =
      !["queued", "running"].includes(job?.state) || this.stopping.has(job?.id);
    this.select.disabled = !this.choices.length || this.clearing;
    this.more.hidden = this.choices.length < 2;
    this.status.textContent = this.pending
      ? `Waiting for block ${this.pending.index + 1} in ${this.choice.label}. Playback will start when it is ready.${job?.error ? " · " + job.error : ""}`
      : job || inventory.recording
        ? `${inventoryLabel(inventory)}${job && !activeJob(job) && !inventory.recording?.complete ? " · " + preparationState(job) : ""}${job?.error && !inventory.recording?.complete ? " · " + job.error : ""}`
        : this.initialError ||
          (this.choice?.recording_id
            ? ""
            : this.choice?.profile
              ? this.data.tools_available
                ? "Press Play to generate and listen in this voice. Completed blocks are reused."
                : "This server can play prepared recordings; generation tools are unavailable here."
              : "No voice or prepared recording is available. Configure a TTS connection in Production.");
    this.blocks.replaceChildren(
      el("h3", { text: "Audio blocks" }),
      el("p", {class: "muted", text: inventoryLabel(inventory) + (activeJob(job) ? " · Grid includes live cached blocks; publication may still be pending." : "")}),
      blockGrid(states, (index) => this.play(index, 0)),
      ...(activeJob(job) ? job.inventory?.queue || [] : []).map((item) =>
        el("p", {
          class: "muted",
          text: `Block ${item.page + 1} · ${generationStatus(item)}`,
        }),
      ),
    );
    this.updateRepairControls(inventory.recording);
    this.generationList();
    this.syncPlayback();
    this.player.syncControls?.();
    if (this.pending)
      document.getElementById("playing-note").textContent =
        this.status.textContent;
  }
  updateRepairControls(recording) {
    const current = recording && !this.historical && !this.archived && !this.transcriptChanged;
    const allowed = current && this.data.tools_available && canRepair(recording);
    this.audioAudit.setScope(current ? {lecture_id: this.row.id, recording_id: recording.id} : null, Boolean(allowed));
    this.repairControls.hidden = !allowed;
    if (!allowed) return;
    if (this.repairRecording !== recording.id) {
      const previous = this.repairVariant === recording.variant ? this.repairSelect.value : null;
      this.repairRecording = recording.id;
      this.repairVariant = recording.variant;
      this.repairSelect.replaceChildren(...recording.segments.map(s => el("option", {
        value: s.index, text: `Clip ${s.index + 1} · ${recording.pages[s.index].slice(0, 65)}${s.repair ? " · regenerated" : ""}`,
      })));
      if (previous !== null && recording.segments.some(s => String(s.index) === previous)) this.repairSelect.value = previous;
      else if (this.player.row?.id === this.row.id && this.player.recording?.id === recording.id &&
          recording.segments.some(s => s.index === this.player.index)) this.repairSelect.value = String(this.player.index);
      this.repairStatus.textContent = recording.segments.some(s => s.repair && String(s.index) === this.repairSelect.value)
        ? "A regenerated clip is published. Play the selected published clip to hear the current version." : "";
    }
    this.repairPlay.disabled = !recording.segments.length;
    this.repairButton.disabled = this.repairSubmitting || !recording.segments.length ||
      this.jobs.some(job => job.repair && activeJob(job) && job.variant === recording.variant);
  }
  async regenerateClip() {
    const recording = this.inventory.recording;
    if (!canRepair(recording) || this.repairSubmitting || !this.repairSelect.value) return;
    const index = Number(this.repairSelect.value);
    this.repairSubmitting = true;
    this.repairButton.disabled = true;
    try {
      await repairBlocks(this.row, recording, [index]);
      this.repairStatus.textContent = `Clip ${index + 1} repair queued. Existing audio is retained until publication.`;
      await this.poll();
    } catch (error) { this.repairStatus.textContent = error.message; }
    finally { this.repairSubmitting = false; if (!this.disposed) this.render(); }
  }
  voiceOptions(selected = this.select.value) {
    const groups = voiceGroups(
      this.choices,
      this.row,
      this.jobs,
      this.pages,
      selected,
    );
    const signature = JSON.stringify(
      groups.map((group) => [
        group.label,
        group.choices.map((choice) => choice.key),
      ]),
    );
    if (signature !== this.voiceSignature) {
      this.select.replaceChildren(
        ...groups.map((group) =>
          el(
            "optgroup",
            { label: group.label },
            ...group.choices.map((choice) =>
              el("option", { value: choice.key }),
            ),
          ),
        ),
      );
      this.voiceSignature = signature;
    }
    this.select.value = selected;
  }
  catalogOptions() {
    const selected = this.moreSelect.value;
    const query = this.moreSearch.value.trim().toLocaleLowerCase();
    const groups = new Map();
    for (const choice of this.choices) {
      if (
        !`${choice.label} ${choice.profile || ""} ${choice.voice || ""}`
          .toLocaleLowerCase()
          .includes(query)
      )
        continue;
      const label =
        this.data.profiles?.find((profile) => profile.id === choice.profile)
          ?.label || "Installed recordings";
      if (!groups.has(label)) groups.set(label, []);
      const inventory = narratorInventory(choice, this.row, this.jobs, this.pages);
      groups.get(label).push(
        el("option", {
          value: choice.key,
          text: `${choice.label} · ${inventoryLabel(inventory)}`,
        }),
      );
    }
    this.moreSelect.replaceChildren(
      ...[...groups].map(([label, options]) =>
        el("optgroup", { label }, ...options),
      ),
    );
    if (
      [...this.moreSelect.options].some((option) => option.value === selected)
    )
      this.moreSelect.value = selected;
  }
  generationList() {
    const jobs = lectureGenerations(
      this.jobs,
      this.row.id,
      this.recentlyStopped,
    );
    this.generations.replaceChildren(
      el("h3", { text: "Generation for this lecture" }),
      ...jobs.map((job) => {
        const label =
          this.choices.find((choice) => choice.variant === job.variant)
            ?.label || `${job.profile} · ${job.voice}`;
        const active = ["queued", "running"].includes(job.state);
        const coverage = renderedRequestCoverage(job);
        return el(
          "div",
          { class: "generation-item", "data-job": job.id },
          el("strong", { text: (job.repair ? "Clip repair · " : "") + label }),
          el("p", {
            class: "muted",
            text: `${job.profile_revision ? "Recipe " + job.profile_revision.slice(0, 8) : (job.speed || 1) + "× speech"} · ${preparationState(job)} · ${job.requested_blocks ? (job.requested_blocks.length === 1 ? "block " + (job.requested_blocks[0] + 1) + " requested" : job.requested_blocks.length + " blocks requested") : "whole lecture"} · ${coverage.ready}/${coverage.total || "?"} ${coverage.label} rendered (last observed)${earlierTranscript(this.row, job) ? " · earlier transcript" : ""}`,
          }),
          job.error ? el("p", { class: "notice", text: job.error }) : null,
          ...(active ? job.inventory.queue || [] : []).slice(0, 1).map((item) =>
            el("p", {
              class: "muted",
              text: `Block ${item.page + 1} · ${generationStatus(item)}`,
            }),
          ),
          active
            ? el("button", {
                type: "button",
                text: this.stopping.has(job.id)
                  ? "Stopping…"
                  : "Stop generation",
                "aria-label": `Stop generation for ${label}${job.profile_revision ? "" : " at " + (job.speed || 1) + "×"}`,
                disabled: this.stopping.has(job.id),
                onclick: () => this.cancel(job),
              })
            : null,
        );
      }),
      ...(this.queueError
        ? [
            el("p", {
              class: "notice",
              text: "Generation status unavailable: " + this.queueError,
            }),
          ]
        : []),
      ...(jobs.length || this.queueError
        ? []
        : [
            el("p", {
              class: "muted",
              text: "No active generation for this lecture.",
            }),
          ]),
    );
  }
  syncPlayback() {
    const owns = this.player.lectureController === this;
    const label = owns && this.pending ? "Cancel playback"
      : owns && !this.player.audio.paused ? "Pause"
      : (owns ? (this.player.started || this.player.resumeAvailable) : this.progress) ? "Resume" : "Play";
    if (this.playButton.textContent !== label) this.playButton.textContent = label;
  }
  togglePlayback() {
    if (this.player.lectureController === this) this.player.toggle();
    else this.play();
  }
  cancelPlayback() {
    this.pending = null;
    this.epoch++;
    this.player.audio.pause();
    this.render();
  }
  play(index = null, seconds = null) {
    if (this.player.lectureController !== this) this.choose(false, true);
    this.player.play(index ?? this.target?.index ?? this.player.index, seconds);
  }
  playPrepared(index = null, seconds = null) {
    const recording = this.player.lectureController === this ? this.player.recording
      : this.row.recordings.find(r => r.id === this.choice?.recording_id);
    const target = index ?? this.target?.index ?? (this.player.row?.id === this.row.id ? this.player.index : 0);
    if (!recording?.segments.some((segment) => segment.index === target)) {
      this.message("The next lecture has no prepared audio for the selected voice. Choose an available voice or press Play to generate it.");
      return;
    }
    this.play(target, seconds);
  }
  playPublishedBlock(index, seconds) {
    const recording = this.inventory.recording;
    if (!recording?.segments.some(segment => segment.index === index)) return false;
    this.pending = null;
    this.player.open(this.row, null, recording.id);
    this.onChange?.();
    this.render();
    this.player.play(index, seconds);
    return true;
  }
  async require(index, seconds) {
    if (this.playPublishedBlock(index, seconds)) return;
    if (this.transcriptChanged) {
      this.showError(new Error("The spoken transcript changed. Open the current lecture before generating more audio."));
      return;
    }
    if (!this.choice?.profile || !this.data.tools_available || this.choice.available === false) {
      this.showError(
        new Error(
          "Audio for this voice is not generated, and generation is unavailable on this server. Choose a prepared voice or configure TTS in Production.",
        ),
      );
      return;
    }
    this.pending = {
      index,
      seconds:
        seconds ?? (this.target?.index === index ? this.target.seconds : 0),
      epoch: this.epoch,
    };
    const blocks = blockWindow(
      index,
      this.pages.length,
      this.continueBlocks.checked ? this.ahead.value : 0,
    );
    if (coversBlocks(this.inventory.job, blocks)) {
      this.render();
      await this.poll();
    }
    else await this.prepare(true);
  }
  queueAhead(index) {
    if (
      !this.continueBlocks.checked ||
      !this.choice?.profile ||
      !this.data.tools_available
    )
      return;
    const blocks = blockWindow(index, this.pages.length, this.ahead.value);
    const { job } = this.inventory;
    if (!blocks.length || blocks.every((index) => this.inventory.states[index] === "ready") || coversBlocks(job, blocks)) return;
    this.prepare(false, blocks);
  }
  async clearVoiceCache() {
    const choice = this.choice;
    if (this.transcriptChanged || !choice?.profile || this.clearing || this.submitting) return;
    const prompt = choice.fixed_recipe ? `Clear cached audio for ${choice.label}, revision ${choice.profile_revision.slice(0,8)}, in this lecture? Other profiles and revisions remain available. Historical files remain for later garbage collection.` : `Clear cached audio for ${choice.voice} (${choice.profile}) in this lecture at all generation speeds? Other voices are kept. Historical media files remain available for later garbage collection. You can then generate fresh audio with the current title settings.`;
    if (!globalThis.confirm(prompt)) return;
    this.clearing = true;
    this.epoch++;
    this.pending = null;
    if (this.player.lectureController === this) this.player.audio.pause();
    this.render();
    try {
      await post("/api/library/production/clear-cache", {
        lecture_id: this.row.id, revision: this.row.revision, spoken_sha256: this.row.spoken_sha256,
        profile: choice.profile, ...(choice.fixed_recipe ? {profile_revision: choice.profile_revision} : {voice: choice.voice}),
      });
      this.row = await api("/api/library/lectures/" + encodeURIComponent(this.row.id));
      this.jobs = (await api(this.jobsURL())).jobs;
      await this.loadOptions();
      if (this.disposed || !this.active()) return;
      this.choose(false);
      this.message("Voice cache cleared. Play or cache the lecture to generate fresh audio.");
    } catch (error) { this.showError(error); }
    finally { this.clearing = false; if (!this.disposed) this.render(); }
  }
  async prepare(forPlayback, blocks = null) {
    if (this.transcriptChanged || this.submitting || this.clearing || !this.data.tools_available) return;
    const choice = this.choice;
    if (!choice?.profile) return;
    const epoch = this.epoch;
    this.submissionEpoch = epoch;
    if (forPlayback)
      blocks = blockWindow(
        this.pending.index,
        this.pages.length,
        this.continueBlocks.checked ? this.ahead.value : 0,
      );
    this.submitting = true;
    this.render();
    try {
      const job = await post("/api/library/production/prepare", {
        lecture_id: this.row.id,
        revision: this.row.revision,
        spoken_sha256: this.row.spoken_sha256,
        profile: choice.profile,
        ...(choice.fixed_recipe ? {profile_revision: choice.profile_revision} : {voice: choice.voice, speed: choice.speed}),
        ...(choice.base_recording_id
          ? { base_recording_id: choice.base_recording_id }
          : {}),
        ...(blocks === null ? {} : { blocks }),
      });
      this.jobs = this.jobs
        .filter((existing) => existing.id !== job.id)
        .concat(job);
      if (epoch === this.epoch) {
        this.render();
        if (forPlayback) await this.poll();
      }
    } catch (error) {
      if (epoch === this.epoch) {
        this.pending = null;
        this.showError(error);
      }
    } finally {
      if (this.submissionEpoch === epoch) {
        this.submitting = false;
        this.cache.disabled =
          !this.choice?.profile ||
          !this.data.tools_available ||
          (["queued", "running"].includes(this.inventory.job?.state) &&
            this.inventory.job.requested_blocks === null);
      }
    }
  }
  async refreshPublished() {
    if (this.historical || this.archived || this.disposed || this.clearing || !this.active() || this.refreshingPublished) return;
    this.refreshingPublished = true;
    this.refreshRequired = true;
    const speed = this.speed.value;
    try {
      const row = await api("/api/library/lectures/" + encodeURIComponent(this.row.id));
      if (this.disposed || !this.active() || this.clearing) return;
      const wasChanged = this.transcriptChanged;
      this.transcriptChanged = !sameTranscript(this.row, row);
      if (this.transcriptChanged || (row.origin.release === this.row.origin.release && row.revision === this.row.revision)) {
        this.refreshRequired = false;
        if (wasChanged !== this.transcriptChanged) this.render();
        return;
      }
      const data = await api("/api/library/production/narrators?" + new URLSearchParams({
        lecture_id: row.id, release: row.origin.release, speed,
      }));
      if (this.disposed || !this.active() || this.clearing) return;
      if (speed !== this.speed.value) return;
      const selected = this.choice;
      this.row = row;
      this.data = data;
      this.choices = data.choices;
      const choice = this.choices.find(c => c.key === selected?.key) ||
        this.choices.find(c => c.recording_id && c.recording_id === selected?.recording_id) ||
        preferredNarrator(this.choices, data, {targetVariant: this.targetVariant});
      this.pages = row.recordings.find(r => r.id === choice?.recording_id)?.pages || choice?.pages || data.pages;
      if (selected && choice?.variant !== selected.variant) this.pending = null;
      this.voiceSignature = null;
      this.voiceOptions(choice?.key || "");
      this.refreshRequired = false;
      this.render();
      this.onChange?.();
    } finally {
      this.refreshingPublished = false;
    }
  }
  async poll() {
    if (this.polling || this.clearing) return;
    this.lastPoll = Date.now();
    this.checkGenerationHealth();
    this.polling = true;
    const epoch = this.epoch;
    try {
      const jobs = (await api(this.jobsURL())).jobs;
      if (epoch !== this.epoch || this.disposed) return;
      const signature = JSON.stringify(jobs);
      const changed = signature !== this.jobsSignature || this.queueError;
      const publishedChanged = jobs.some(job => job.published && !this.jobs.some(old => old.id === job.id && old.published === job.published));
      this.jobs = jobs;
      this.queueError = null;
      if (changed) this.render();
      if (publishedChanged || this.refreshRequired) await this.refreshPublished().catch(error => this.showError(error));
      if (epoch !== this.epoch || this.disposed) return;
      const { job } = this.inventory;
      const pending = this.pending;
      if (!pending) return;
      if (this.playPublishedBlock(pending.index, pending.seconds)) return;
      if (!job) return;
      if (terminalJob(job)) {
        this.pending = null;
        this.showError(
          new Error(
            job.error || `Generation ${job.state}. Press Play to retry.`,
          ),
        );
        return;
      }
      if (job.state === "running" && pending.priorityAttempt !== job.attempts) {
        await post(`/api/library/production/jobs/${job.id}/playback`, {
          index: pending.index,
        });
        pending.priorityAttempt = job.attempts;
        if (epoch !== this.epoch || this.pending !== pending || this.disposed)
          return;
      }
      if (
        job.inventory.states?.[pending.index] !== "ready" &&
        job.state !== "ready"
      )
        return;
      let row;
      if (job.published) {
        row = await api(
          "/api/library/lectures/" + encodeURIComponent(this.row.id),
        );
        if (
          !sameTranscript(this.row, row) ||
          !row.recordings.some((r) => r.variant === job.variant && r.segments.some(s => s.index === pending.index))
        )
          row = null;
      }
      row ||= await api(`/api/library/production/jobs/${job.id}/playback`);
      if (epoch !== this.epoch || this.pending !== pending || this.disposed)
        return;
      const recording = row.recordings.find((r) => r.variant === job.variant && r.segments.some(s => s.index === pending.index));
      if (!recording?.segments.some((s) => s.index === pending.index)) return;
      // Job playback can serve cached blocks before publication. Do not insert
      // that ephemeral recording into the published catalog or narrator choice.
      if (!sameTranscript(this.row, row)) return;
      this.pending = null;
      this.player.open(row, null, recording.id);
      this.onChange?.();
      this.render();
      this.player.play(pending.index, pending.seconds);
    } finally {
      this.polling = false;
    }
  }
  async cancel(job = this.inventory.job) {
    if (!job || this.stopping.has(job.id)) return;
    if (
      matchesJob(this.row, job, this.choice)
    ) {
      this.pending = null;
      this.epoch++;
      if (this.player.lectureController === this) this.player.audio.pause();
    }
    this.stopping.add(job.id);
    this.render();
    try {
      const result = await api("/api/library/production/jobs/" + job.id, {
        method: "DELETE",
      });
      this.recentlyStopped.add(job.id);
      this.jobs = this.jobs.map((item) =>
        item.id === job.id ? { ...item, ...result } : item,
      );
      this.render();
      await this.poll();
    } catch (error) {
      this.showError(error);
    } finally {
      this.stopping.delete(job.id);
      this.generationList();
    }
  }
  showError(error) {
    this.status.textContent = error.message;
    this.message(error.message);
  }
  dispose() {
    this.disposed = true;
    this.pending = null;
    clearInterval(this.timer);
  }
}
