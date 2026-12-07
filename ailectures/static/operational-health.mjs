// Displays the server's operational health projection (/api/library/health).
// The server owns these facts; this module only summarizes and renders them.
import { api, el } from "./api.mjs";

const sum = (values) => values.reduce((total, value) => total + value, 0);

export function healthModel(report, now = Date.now() / 1000) {
  const reconciliation = report.reconciliation || {};
  const backends = (report.speech_backends || []).map((backend) => {
    const kinds = Object.values(backend.by_kind || {});
    const admitted = sum(kinds.map((kind) => kind.admitted || 0));
    return {
      backend: backend.backend,
      limit: backend.limit,
      active: backend.active || 0,
      waiting: sum(Object.values(backend.waiting || {})),
      oldestWait: backend.oldest_wait_seconds || 0,
      admitted,
      promoted: sum(kinds.map((kind) => kind.promoted || 0)),
      meanWait: admitted ? sum(kinds.map((kind) => kind.wait_seconds || 0)) / admitted : 0,
      meanSynthesis: admitted ? sum(kinds.map((kind) => kind.held_seconds || 0)) / admitted : 0,
    };
  });
  return {
    degraded: report.status !== "ok",
    warnings: report.warnings || [],
    lastSuccessAge:
      reconciliation.last_success == null ? null : Math.max(0, now - reconciliation.last_success),
    consecutiveFailures: reconciliation.consecutive_failures || 0,
    jobs: report.production?.states || {},
    recentFailures: report.production?.recent_failures || [],
    quarantined: report.catalog?.quarantined_activations || [],
    backends,
    custom: report.custom_workspace || null,
  };
}

const seconds = (value) => (value < 10 ? value.toFixed(1) : Math.round(value)) + " s";

function backendLine(backend) {
  const parts = [
    `${backend.active}/${backend.limit ?? "–"} synthesizing`,
    `${backend.waiting} waiting`,
  ];
  if (backend.waiting) parts.push(`oldest wait ${seconds(backend.oldestWait)}`);
  if (backend.admitted)
    parts.push(
      `average wait ${seconds(backend.meanWait)}, synthesis ${seconds(backend.meanSynthesis)}`,
      `${backend.promoted} promoted`,
    );
  return el("li", { text: `${backend.backend}: ${parts.join(" · ")}` });
}

export async function renderHealth(target, { detailed = false } = {}) {
  const report = await api("/api/library/health");
  if (!target.isConnected) return report;
  const model = healthModel(report);
  const jobs = Object.entries(model.jobs)
    .map(([state, count]) => `${count} ${state}`)
    .join(", ");
  target.replaceChildren(
    el("h2", { text: "Server health" }),
    el("p", {
      role: "status",
      text: model.degraded ? "Needs attention" : "Healthy",
    }),
    model.warnings.length
      ? el("ul", { class: "notice" }, ...model.warnings.map((text) => el("li", { text })))
      : null,
    el("p", {
      class: "muted",
      text:
        (model.lastSuccessAge == null
          ? "Catalog not yet refreshed"
          : `Catalog refreshed ${seconds(model.lastSuccessAge)} ago`) +
        (jobs ? ` · Preparation requests: ${jobs}` : ""),
    }),
    model.backends.length
      ? el("ul", { class: "muted" }, ...model.backends.map(backendLine))
      : el("p", { class: "muted", text: "No speech synthesis has run in this server process." }),
    detailed && model.custom
      ? el("p", {
          class: "muted",
          text: `Custom reader storage: ${model.custom.root}${model.custom.enabled ? "" : " (disabled)"}`,
        })
      : null,
  );
  return report;
}
