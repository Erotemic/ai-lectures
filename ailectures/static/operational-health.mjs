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
    // Server time per endpoint since the server started (recent window).
    endpoints: report.request_timings?.endpoints || [],
  };
}

/**
 * This page load as the browser measured it: library milestones (ms since
 * navigation start) and the slowest API requests, with the server's own time
 * from its Server-Timing header when the browser exposes it.
 */
export function pageLoadTimings(performance = globalThis.performance, limit = 8) {
  if (!performance?.getEntriesByType) return { milestones: [], requests: [] };
  const milestones = performance.getEntriesByType("mark")
    .filter((entry) => entry.name.startsWith("library:"))
    .map((entry) => ({ name: entry.name.slice(8), ms: Math.round(entry.startTime) }));
  const requests = performance.getEntriesByType("resource")
    .filter((entry) => new URL(entry.name, "http://local").pathname.includes("/api/"))
    .map((entry) => ({
      path: new URL(entry.name, "http://local").pathname,
      ms: Math.round(entry.duration),
      server_ms: entry.serverTiming?.find((timing) => timing.name === "app")?.duration ?? null,
      bytes: entry.transferSize || 0,
    }))
    .sort((a, b) => b.ms - a.ms)
    .slice(0, limit);
  return { milestones, requests };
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

// One view's refresh history. A failed refresh keeps the last successful
// report but marks it stale and records the failure; nothing is hidden.
export function nextHealthState(state, outcome, now = Date.now() / 1000) {
  if (outcome.report)
    return { report: outcome.report, receivedAt: now, error: null, failedAt: null, failures: 0 };
  const error = outcome.error?.message || String(outcome.error ?? "unknown error");
  return { ...(state || {}), error, failedAt: now, failures: (state?.failures || 0) + 1 };
}

export function healthHeadline(state, now = Date.now() / 1000) {
  if (!state?.report)
    return state?.error
      ? { stale: true, text: `Server health unavailable: ${state.error}` }
      : { stale: false, text: "Checking server health…" };
  const status = healthModel(state.report, now).degraded ? "Needs attention" : "Healthy";
  if (!state.error) return { stale: false, text: status };
  const attempts = state.failures === 1 ? "" : ` (${state.failures} attempts)`;
  return {
    stale: true,
    text: `Health refresh failed${attempts}: ${state.error}. Showing the last report, ` +
      `received ${seconds(Math.max(0, now - state.receivedAt))} ago, which may be out of date: ${status}.`,
  };
}

function draw(target, state, detailed) {
  const headline = healthHeadline(state);
  if (!state?.report) {
    target.replaceChildren(
      el("h2", { text: "Server health" }),
      el("p", { role: "status", class: headline.stale ? "notice" : "muted", text: headline.text }),
    );
    return;
  }
  const model = healthModel(state.report);
  const jobs = Object.entries(model.jobs)
    .map(([state, count]) => `${count} ${state}`)
    .join(", ");
  target.replaceChildren(...[
    el("h2", { text: "Server health" }),
    el("p", { role: "status", class: headline.stale ? "notice" : "", text: headline.text }),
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
    detailed ? timingDetails(model) : null,
  ].filter(Boolean));
}

function timingDetails(model) {
  const page = pageLoadTimings();
  const ms = (value) => `${Math.round(value).toLocaleString()} ms`;
  return el("details", { class: "timing-details" },
    el("summary", { text: "Response times" }),
    page.milestones.length
      ? el("p", { class: "muted", text: "This page load: " + page.milestones.map((m) => `${m.name.replaceAll("-", " ")} at ${ms(m.ms)}`).join(" · ") })
      : null,
    page.requests.length
      ? el("ul", { class: "muted" }, ...page.requests.map((r) => el("li", {
          text: `${r.path}: ${ms(r.ms)}${r.server_ms == null ? "" : ` (server ${ms(r.server_ms)})`}`,
        })))
      : null,
    model.endpoints.length
      ? el("ul", { class: "muted" }, ...model.endpoints.slice(0, 10).map((e) => el("li", {
          text: `Server ${e.endpoint}: median ${ms(e.p50_ms)}, 95th percentile ${ms(e.p95_ms)}, slowest ${ms(e.max_ms)} (${e.requests.toLocaleString()} requests)`,
        })))
      : null);
}

// A health panel that survives re-rendering of its page: refresh(target)
// fetches, folds the outcome into its state, and draws into the target.
export function healthView({ detailed = false, fetch = () => api("/api/library/health") } = {}) {
  let state = null;
  return {
    get state() { return state; },
    async refresh(target) {
      try {
        state = nextHealthState(state, { report: await fetch() });
      } catch (error) {
        state = nextHealthState(state, { error });
      }
      if (target?.isConnected) draw(target, state, detailed);
      return state;
    },
  };
}
