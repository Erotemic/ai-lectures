import {api, post, el, lectureURL} from "./api.mjs";

export const canRepair = recording => Boolean(recording && !recording._job &&
  recording.generator?.profile && recording.generator?.profile_revision);

export function repairBlocks(row, recording, blocks) {
  return post("/api/library/production/repair", {
    lecture_id: row.id, spoken_sha256: row.spoken_sha256,
    recording_id: recording.id, blocks,
  });
}

// One read-only audit per workspace. Keep the scan result bound to its original
// scope; selecting a different voice never attaches an old result to it.
export class AudioAuditControl {
  constructor({onQueued = () => {}, global = false} = {}) {
    this.onQueued = onQueued;
    this.global = global;
    this.status = el("p", {role: "status", class: "muted"});
    this.results = el("div");
    this.scanButton = el("button", {type: "button", text: "Scan for silent or damaged audio", onclick: () => this.scan()});
    this.root = el("details", {class: "section audio-tools"},
      el("summary", {text: "Audio quality audit"}),
      el("p", {class: "muted", text: "Read-only scan of published clips using FFmpeg: silence, near silence, missing bytes, checksum errors and decode failures. Quiet speech may be flagged; an audible but incorrect reading may not be detected."}),
      this.scanButton, this.status, this.results);
    if (global) this.setScope({}, false);
  }
  setScope(scope, allowRepair) {
    this.allowRepair = allowRepair;
    const signature = JSON.stringify(scope);
    if (signature === this.signature) {
      this.root.hidden = scope == null;
      return;
    }
    this.signature = signature;
    this.scope = scope;
    this.root.hidden = scope == null;
    this.scanButton.disabled = !scope;
    this.status.textContent = "";
    this.results.replaceChildren();
  }
  async scan() {
    const scope = this.scope, signature = this.signature;
    if (!scope) return;
    const current = () => this.root.isConnected && signature === this.signature;
    this.scanButton.disabled = true;
    this.status.textContent = "Starting audio scan…";
    this.results.replaceChildren();
    try {
      let run = await post("/api/library/audio-audit", scope);
      while (run.state === "running" && current()) {
        this.status.textContent = `Scanning ${run.progress.checked} / ${run.progress.total ?? "?"} clips…`;
        await new Promise(resolve => setTimeout(resolve, 1000));
        if (current()) run = await api("/api/library/audio-audit/" + encodeURIComponent(run.id));
      }
      if (!current()) return;
      if (run.state !== "complete") throw new Error(run.error || "The scan did not finish");
      const report = run.report;
      this.status.textContent = `${report.files_checked} files checked · ${report.findings.length} flagged blocks · near-silence threshold ${report.threshold_dbfs} dBFS`;
      const download = el("button", {type: "button", text: "Download full report (JSON)", onclick: () => {
        const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + "\n"], {type: "application/json"}));
        const a = el("a", {href: url, download: "audio-audit.json"});
        a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      }});
      const entries = report.findings.slice(0, 100).map(item => this.finding(item));
      this.results.replaceChildren(download, ...entries);
      if (report.findings.length > 100) this.results.append(el("p", {class: "muted", text: "First 100 findings shown; download the complete report for the rest."}));
    } catch (error) {
      if (current()) this.status.textContent = error.message;
    } finally {
      if (current()) this.scanButton.disabled = false;
    }
  }
  finding(item) {
    const detail = el("p", {class: "muted"});
    const action = el("button", {type: "button", text: "Regenerate this clip", onclick: async () => {
      action.disabled = true;
      try {
        await repairBlocks({id: item.lecture, spoken_sha256: item.spoken_sha256}, {id: item.recording}, [item.block]);
        detail.textContent = "Repair queued. Existing audio is retained until a valid replacement is published.";
        await this.onQueued();
      } catch (error) { detail.textContent = error.message; action.disabled = false; }
    }});
    return el("article", {class: "generation-item"},
      this.global ? el("a", {"data-nav": "", href: lectureURL(item.lecture) + "?" + new URLSearchParams({narrator: item.variant}), text: item.lecture}) : null,
      el("p", {text: `${item.label} · block ${item.block + 1} · ${item.issue.replaceAll("_", " ")}${Number.isFinite(item.rms_dbfs) ? ` (${item.rms_dbfs} dBFS)` : ""}`}),
      item.detail ? el("p", {class: "muted", text: item.detail}) : null,
      this.allowRepair && item.repairable ? action : null, detail);
  }
}
