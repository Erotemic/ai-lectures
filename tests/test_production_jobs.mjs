import assert from "node:assert/strict";
import { test } from "node:test";
import { ProductionPanel, partitionJobs } from "../ailectures/static/production.mjs";

test("finished requests leave the working queue while errors remain visible", () => {
  const jobs = [
    { id: "done", state: "ready", published: "release", updated_at: 10 },
    { id: "waiting", state: "queued", created_at: 1 },
    { id: "error", state: "failed", updated_at: 5 },
    { id: "stopped", state: "cancelled", updated_at: 20 },
    { id: "changed", state: "settings_changed", updated_at: 15 },
    { id: "replaced", state: "replaced", updated_at: 18 },
    { id: "working", state: "running", created_at: 2 },
  ];
  const { active, attention, history } = partitionJobs(jobs);
  assert.deepEqual(active.map((job) => job.id), ["working", "waiting"]);
  assert.deepEqual(attention.map((job) => job.id), ["changed", "error"]);
  assert.deepEqual(history.map((job) => job.id), ["stopped", "replaced", "done"]);
  assert.equal(active.length + attention.length + history.length, jobs.length);
  assert.equal(jobs[0].id, "done", "Partitioning does not reorder the API snapshot");
});

test("requeued jobs return to the working queue and variants retain their history", () => {
  const base = { lecture_id: "music:001000", profile: "test", voice: "speaker" };
  const old = { ...base, id: "old", revision: "old", state: "ready", updated_at: 1 };
  const current = { ...base, id: "current", revision: "current", state: "ready", updated_at: 2 };
  let result = partitionJobs([old, current]);
  assert.deepEqual(result.history, [current, old]);
  current.state = "queued";
  result = partitionJobs([old, current]);
  assert.deepEqual(result.history, [old]);
  assert.deepEqual(result.active, [current]);
});

test("unknown states stay visible and older snapshots have stable ordering", () => {
  const result = partitionJobs([
    { id: "b", state: "ready" },
    { id: "a", state: "ready" },
    { id: "unknown", state: "paused" },
  ]);
  assert.deepEqual(result.history.map((job) => job.id), ["a", "b"]);
  assert.equal(result.attention[0].id, "unknown");
  assert.deepEqual(partitionJobs([]), { active: [], attention: [], history: [] });
});

test("unchanged polls keep the existing view and stale responses cannot replace it", async () => {
  const target = { isConnected: true };
  const panel = new ProductionPanel({});
  panel.root = { isConnected: true, querySelector: () => target };
  const draws = [];
  panel.drawJobs = (element, jobs) => draws.push(jobs);
  const snapshot = [{ id: "done", state: "ready" }];
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ jobs: snapshot }) });
  await panel.showJobs();
  await panel.showJobs();
  assert.equal(draws.length, 1);

  const replies = [];
  globalThis.fetch = () => new Promise((resolve) => replies.push(resolve));
  const older = panel.showJobs();
  const newer = panel.showJobs();
  const current = [{ id: "next", state: "running" }];
  replies[1]({ ok: true, json: async () => ({ jobs: current }) });
  await newer;
  replies[0]({ ok: true, json: async () => ({ jobs: snapshot }) });
  await older;
  assert.equal(draws.length, 2);
  assert.deepEqual(draws.at(-1), current);
});


test("stale job cards queue a replacement directly, disable duplicate clicks and surface rejection", async () => {
  class Element {
    constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.listeners = {}; }
    append(...children) { this.children.push(...children); }
    setAttribute(key, value) {
      this[key] = value;
      if (key.startsWith("data-")) this.dataset[key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
    }
    addEventListener(event, handler) { this.listeners[event] = handler; }
  }
  globalThis.document = { createElement: tag => new Element(tag) };
  const all = node => [node, ...node.children.filter(child => child instanceof Element).flatMap(all)];
  const row = { id: "music:001000", spoken_sha256: "new", title: "Lecture" };
  const panel = new ProductionPanel({ catalog: () => ({ lectures: [row] }), link: (text, href) => {
    const node = new Element("a"); node.textContent = text; node.href = href; return node;
  }});
  const job = { id: "stale", lecture_id: row.id, state: "settings_changed", spoken_sha256: "old",
    profile: "voice-original", requested_blocks: null, inventory: { states: ["queued"] } };
  const card = panel.jobCard(job);
  const button = all(card).find(node => node.dataset.recoverJob);
  assert.ok(button);
  const status = {};
  panel.root = { querySelectorAll: () => [button], querySelector: () => status };
  let refreshes = 0;
  panel.showJobs = async () => { refreshes++; };
  let resolveRequest, requests = 0;
  globalThis.fetch = (url, options) => {
    assert.ok(url.endsWith("/jobs/stale/reprepare"));
    assert.equal(options.method, "POST");
    assert.deepEqual(JSON.parse(options.body), {});
    requests++;
    return new Promise(resolve => { resolveRequest = resolve; });
  };
  const pending = button.listeners.click();
  assert.equal(button.disabled, true);
  await button.listeners.click();
  assert.equal(requests, 1);
  resolveRequest({ ok: false, status: 400, json: async () => ({ error: "Profile archived" }) });
  await pending;
  assert.equal(button.disabled, false);
  assert.match(status.textContent, /Profile archived/);
  assert.ok(all(panel.jobCard(job)).some(node => node.role === "alert" && node.textContent.includes("Profile archived")));
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ ...job, id: "new", state: "queued" }) });
  await button.listeners.click();
  assert.equal(refreshes, 2);
  assert.equal(panel.recoveryErrors.has(job.id), false);
  assert.match(status.textContent, /queued/);
  assert.ok(!all(panel.jobCard({ ...job, state: "replaced" })).some(node => node.dataset.recoverJob));
  assert.ok(!all(panel.jobCard({ ...job, state: "running" })).some(node => node.dataset.recoverJob));
  assert.ok(!all(panel.jobCard({ ...job, spoken_sha256: "new", repair: { blocks: [0] } })).some(node => node.dataset.recoverJob));
});
