import { api, el, getStored, store } from "./api.mjs";

function oldPreference(key) {
  try {
    return JSON.parse(localStorage.getItem("dkps-audio-" + key));
  } catch {
    return null;
  }
}

export class NarrationControls {
  constructor(
    profiles,
    { profileId = "narration-profile", discover = false, compact = false } = {},
  ) {
    this.profiles = profiles;
    this.toolsAvailable = profiles.tools_available;
    this.discover = discover;
    this.root = el("div");
    this.profile = el(
      "select",
      { id: profileId, "aria-label": "Narrator profile" },
      ...profiles.profiles.map((profile) =>
        el("option", {
          value: profile.id,
          text:
            profile.label +
            (profile.output_format === "ogg" ? " · Ogg Opus" : "") +
            (profile.reachable === false || profile.available === false
              ? " · unavailable"
              : ""),
          disabled: profile.available === false,
        }),
      ),
    );
    const remembered = getStored(
      "production-profile",
      oldPreference("profile"),
    );
    const selectable = profiles.profiles.filter(
      (row) => row.available !== false,
    );
    this.profile.value = selectable.some((row) => row.id === remembered)
      ? remembered
      : selectable.find((row) => row.id === profiles.default_profile)?.id ||
        selectable[0]?.id ||
        "";
    this.fixedProfiles = profiles.schema === "voice-profiles-v1";
    if (this.fixedProfiles) {
      const note = el("p", { class: "muted" });
      const update = () => {
        const row = this.selectedProfile();
        note.textContent = row
          ? `${row.model} · ${row.output_format === "ogg" ? "Ogg Opus" : "MP3"} · saved recipe ${row.revision.slice(0, 8)}${row.available ? "" : " · backend unavailable"}`
          : "Choose a saved voice profile.";
      };
      this.profile.setAttribute("aria-label", "Voice profile");
      this.profile.onchange = () => {
        store("production-profile", this.profile.value);
        this.rememberChoice();
        update();
        this.onChange?.();
      };
      this.root.append(
        el("label", {}, "Voice profile", this.profile),
        note,
        el("a", {
          href: "/settings#voice-profiles",
          "data-nav": "",
          text: "Manage saved voice profiles",
        }),
      );
      update();
      return;
    }
    this.voice = el("select", { "aria-label": "Voice" });
    this.speed = el(
      "select",
      { "aria-label": "Speech generation speed" },
      ...[0.75, 0.9, 1, 1.1, 1.25, 1.5].map((value) =>
        el("option", { value, text: value + "×" }),
      ),
    );
    this.speed.value = String(
      getStored("speech-speed", oldPreference("ttsSpeed") || 1),
    );
    this.note = el("p", { class: "muted", role: "status" });
    this.custom = el("input", {
      type: "text",
      "aria-label": "Voice ID",
      autocomplete: "off",
      spellcheck: "false",
    });
    const advanced = el(
      "div",
      { class: "filters" },
      el("label", {}, "Voice", this.voice),
      el("label", {}, "Speech speed", this.speed),
    );
    const details = el(
      "details",
      {},
      el("summary", { text: "Voice and speech settings" }),
      compact ? advanced : null,
      this.note,
      el("button", {
        type: "button",
        text: "Refresh voice list",
        onclick: () => this.loadVoices(true, this.voice.value),
      }),
      el("label", {}, "Or enter another installed voice ID", this.custom),
    );
    this.root.append(
      el(
        "div",
        { class: "filters" },
        el("label", {}, "Narrator (registered TTS profile)", this.profile),
      ),
      ...(compact ? [] : [advanced]),
      details,
    );
    this.profile.onchange = () => {
      this.loadVoices(
        this.discover && this.selectedProfile()?.reachable === true,
      );
      this.rememberChoice();
      this.onChange?.();
    };
    this.voice.onchange = () => {
      this.custom.value = "";
      store("production-voice:" + this.profile.value, this.voice.value);
      this.rememberChoice();
      this.onChange?.();
    };
    this.custom.onchange = () => {
      if (this.custom.value.trim())
        store(
          "production-voice:" + this.profile.value,
          this.custom.value.trim(),
        );
      this.rememberChoice();
      this.onChange?.();
    };
    this.speed.onchange = () => {
      store("speech-speed", Number(this.speed.value));
      this.onChange?.();
    };
    this.loadVoices(
      this.discover && this.selectedProfile()?.reachable === true,
    );
  }
  selectedProfile() {
    return this.profiles.profiles.find(
      (profile) => profile.id === this.profile.value,
    );
  }
  rememberChoice() {
    if (this.fixedProfiles) {
      store("narrator-choice", "profile:" + this.profile.value);
      return;
    }
    const settings = this.settings();
    store("narrator-choice", `tts:${settings.profile}:${settings.voice}`);
  }
  settings() {
    if (this.fixedProfiles)
      return {
        profile: this.profile.value,
        profile_revision: this.selectedProfile()?.revision,
      };
    return {
      profile: this.profile.value,
      voice: this.custom.value.trim() || this.voice.value,
      speed: Number(this.speed.value),
    };
  }
  options(names, registered, selected) {
    const labels = new Map(registered.map((row) => [row.voice, row.label]));
    this.voice.replaceChildren(
      ...[...new Set([...names, selected].filter(Boolean))].map((voice) =>
        el("option", { value: voice, text: labels.get(voice) || voice }),
      ),
    );
    this.voice.value = selected || names[0] || "";
  }
  async loadVoices(probe = false, preferred = null) {
    if (this.fixedProfiles) return;
    const token = (this.token = (this.token || 0) + 1),
      selected = this.profile.value;
    store("production-profile", selected);
    this.custom.value = "";
    const voice =
      preferred ||
      getStored(
        "production-voice:" + selected,
        oldPreference("voice-" + selected),
      ) ||
      this.selectedProfile()?.voice ||
      "";
    this.options([this.selectedProfile()?.voice].filter(Boolean), [], voice);
    this.note.textContent = "Loading known narrators…";
    try {
      const data = await api(
        "/api/library/production/voices?" +
          new URLSearchParams({
            profile: selected,
            ...(probe ? { probe: "1" } : {}),
          }),
      );
      if (token !== this.token || selected !== this.profile.value) return;
      this.options(
        data.voices,
        data.registered,
        this.voice.value || data.default_voice,
      );
      this.note.textContent = `${data.voices.length} known narrators · ${data.registered.length} registered`;
    } catch (error) {
      if (token === this.token) this.note.textContent = error.message;
    }
  }
}

export function matchesPreparation(item, settings) {
  return (
    item.profile === settings.profile &&
    (settings.profile_revision
      ? item.profile_revision === settings.profile_revision
      : item.voice === settings.voice && (item.speed ?? item.speech_speed ?? 1) === settings.speed)
  );
}

export function audioPreparationCoverage(lectures, jobs = [], settings = null) {
  const byId = new Map(lectures.filter(row => row?.kind === "audio").map(row => [row.id, row]));
  const active = jobs.filter(job => {
    const row = byId.get(job.lecture_id);
    return row && row.spoken_sha256 === job.spoken_sha256 &&
      ["queued", "running"].includes(job.state) && (!settings || matchesPreparation(job, settings));
  });
  const scheduled = new Set(active.filter(job => job.requested_blocks === null).map(job => job.lecture_id));
  const missing = [];
  let ready = 0, partial = 0, generating = 0;
  for (const row of byId.values()) {
    const recordings = (row.recordings || []).filter(recording =>
      (!recording.spoken_sha256 || recording.spoken_sha256 === row.spoken_sha256) &&
      (!settings || recording.generator && matchesPreparation(recording.generator, settings)),
    );
    if (recordings.some(recording => recording.complete)) {
      ready++;
    } else {
      if (recordings.length) partial++;
      if (scheduled.has(row.id)) generating++;
      else missing.push(row.id);
    }
  }
  return { active, ready, partial, missing, total: byId.size, generating };
}

const bulkAudioCounts = new WeakMap();

export function refreshBulkAudioCounts(root) {
  for (const control of root.querySelectorAll(".bulk-audio-control")) bulkAudioCounts.get(control)?.();
}

export function bulkAudioControl(lectures, scope, { byId, canStop = false } = {}) {
  const coverage = audioPreparationCoverage(lectures);
  if (!coverage.total) return null;
  const audioRows = lectures.filter(row => row?.kind === "audio");
  const getRows = () => byId ? audioRows.map(row => byId(row.id)) : audioRows;
  const count = el("small");
  const control = el("button", {
    class: "bulk-audio-control",
    type: "button",
    "aria-label": "Generate all audio for " + scope,
    onclick: () => openBulkAudio(getRows, scope, canStop),
  }, "Generate all audio", count);
  const update = ({ total, ready } = audioPreparationCoverage(getRows())) => {
    const incomplete = total - ready;
    count.textContent = incomplete === 1 ? "1 needs audio"
      : incomplete ? incomplete.toLocaleString() + " need audio" : "Audio complete";
    control.setAttribute("aria-description", count.textContent);
    control.hidden = !total;
  };
  update(coverage);
  bulkAudioCounts.set(control, update);
  return control;
}

function openBulkAudio(lectures, scope, canStop) {
  const heading = el("h2", { id: "bulk-audio-heading", text: "Generate all audio" });
  const coverageLine = el("p", { class: "muted" });
  const controls = el("div");
  const queueLine = el("p", { role: "status", class: "muted" });
  const status = el("p", { role: "status" });
  const anyVoice = el("input", { type: "checkbox" });
  const mode = el("label", { class: "check", hidden: true }, anyVoice, "Count audio in any voice");
  const submit = el("button", { type: "button", class: "primary", disabled: true, text: "Queue missing audio" });
  const stop = el("button", { type: "button", hidden: true, text: "Stop generation for this voice" });
  const close = el("button", { type: "button", text: "Close", onclick: () => dialog.close() });
  const dialog = el("dialog", { class: "bulk-audio-dialog", "aria-labelledby": heading.id },
    heading, el("p", { class: "bulk-audio-scope", text: scope }),
    coverageLine, controls, mode, queueLine,
    el("div", { class: "actions" }, submit, stop, close),
    status,
    el("a", { href: "/production#jobs", "data-nav": "", text: "View generation queue" }),
  );
  let jobs = [], narrator, pollTimer, polling = false, busy = false, available = false, queueLoaded = false;
  let queueVersion = 0;
  const jobsURL = "/api/library/production/jobs?active=1";
  function render() {
    const rows = lectures();
    const settings = narrator?.settings();
    const selected = settings ? audioPreparationCoverage(rows, jobs, settings) : null;
    const coverage = selected && !anyVoice.checked ? "voice" : "any";
    const target = coverage === "voice" ? selected : audioPreparationCoverage(rows, jobs);
    const coverageLabel = coverage === "voice" ? "in this voice" : "in any voice";
    coverageLine.textContent = [
      `${target.ready.toLocaleString()} of ${target.total.toLocaleString()} complete ${coverageLabel}`,
      target.partial.toLocaleString() + " partial",
      (target.total - target.ready - target.partial).toLocaleString() + " without current audio",
    ].join(" · ");
    if (queueLoaded) {
      queueLine.textContent = [
        target.generating.toLocaleString() + " queued or running",
        target.missing.length.toLocaleString() + " to queue",
      ].join(" · ");
    }
    const toQueue = target.missing.length;
    submit.disabled = busy || !available || !queueLoaded || !settings?.profile || !toQueue;
    submit.textContent = toQueue && queueLoaded
      ? "Queue " + toQueue.toLocaleString() + (toQueue === 1 ? " lecture" : " lectures")
      : "Queue missing audio";
    stop.hidden = !canStop || !selected?.active.length;
    stop.disabled = busy;
    mode.hidden = !available;
    return { target, selected, settings, coverage };
  }
  async function poll() {
    if (polling || busy || !dialog.open) return;
    polling = true;
    const version = queueVersion;
    try {
      const latest = (await api(jobsURL)).jobs;
      if (version !== queueVersion || !dialog.open) return;
      jobs = latest;
      queueLoaded = true;
      render();
    } catch (error) {
      if (version !== queueVersion || !dialog.open) return;
      queueLoaded = false;
      queueLine.textContent = error.message;
      render();
    } finally {
      polling = false;
    }
  }
  anyVoice.onchange = () => render();
  submit.onclick = async () => {
    const { target, settings, coverage } = render();
    if (submit.disabled) return;
    const voiceLabel = narrator.selectedProfile().label;
    queueVersion++;
    busy = true;
    render();
    status.textContent = "Queueing audio…";
    try {
      const result = await api("/api/library/production/prepare", {
        method: "POST",
        body: JSON.stringify({
          ...settings,
          coverage,
          lecture_ids: target.missing,
        }),
      });
      jobs = [...jobs, ...result.jobs];
      status.textContent = result.jobs.length
        ? "Queued " + result.jobs.length.toLocaleString() + " for " + voiceLabel + "."
        : "This selection is now covered by recordings or the generation queue.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      render();
      await poll();
    }
  };
  stop.onclick = async () => {
    const { selected } = render();
    if (!selected?.active.length || busy) return;
    queueVersion++;
    busy = true;
    render();
    try {
      const results = await Promise.allSettled(selected.active.map(job =>
        api("/api/library/production/jobs/" + job.id, { method: "DELETE" })));
      const error = results.find(result => result.status === "rejected");
      status.textContent = error ? error.reason.message : "Generation stopped for this voice.";
    } finally {
      busy = false;
      await poll();
    }
  };
  dialog.addEventListener("close", () => {
    clearInterval(pollTimer);
    dialog.remove();
  });
  dialog.addEventListener("click", event => {
    if (event.target.closest("a[data-nav]") && !event.ctrlKey && !event.metaKey
        && !event.shiftKey && !event.altKey) dialog.close();
  });
  render();
  document.body.append(dialog);
  dialog.showModal();
  (async () => {
    try {
      // Coverage is useful even on servers with no generation backend.
      const profiles = await api("/api/library/production?probe=0");
      if (!dialog.open) return;
      available = Boolean(profiles.tools_available && profiles.profiles.some(row => row.available !== false));
      if (!available) {
        status.textContent = profiles.playback_only
          ? "Audio generation is disabled on this playback-only server."
          : "Audio generation requires an available voice profile and production tools.";
        return;
      }
      narrator = new NarrationControls(profiles, { profileId: "bulk-audio-profile", compact: true });
      narrator.onChange = () => render();
      controls.append(narrator.root);
      status.textContent = "";
      render();
      pollTimer = setInterval(poll, 4000);
      await poll();
    } catch (error) {
      status.textContent = error.message;
    }
  })();
}
