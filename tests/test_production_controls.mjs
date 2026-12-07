import assert from 'node:assert/strict';
import { ProductionPanel } from '../ailectures/static/production.mjs';
import { bulkAudioControl } from '../ailectures/static/narration.mjs';

const control = {dataset:{cancelJob:'job'},disabled:false,textContent:'Cancel'};
const bulk = {disabled:false};
const status = {};
const messages = [];
const panel = new ProductionPanel({message:(message)=>messages.push(message)});
panel.root = {
  querySelector: selector => selector === "[data-cancel-all]" ? bulk : status,
  querySelectorAll:()=>[control],
};
let refreshes = 0;
panel.showJobs = async ()=>{refreshes++;};
let finish;
let requests = 0;
globalThis.fetch = (url,options)=>{
  requests++;
  assert.ok(url.endsWith('/jobs/job'));
  assert.equal(options.method,'DELETE');
  return new Promise(resolve=>{finish=resolve;});
};
const pending = panel.cancelJob('job');
assert.equal(control.disabled,true);
assert.notEqual(control.textContent,'Cancel');
assert.ok(panel.cancelling.has('job'));
await panel.cancelJob('job');
assert.equal(requests,1);
finish({ok:true,json:async()=>({id:'job',state:'cancelled'})});
await pending;
assert.equal(panel.cancelling.has('job'),false);
assert.equal(refreshes,1);
assert.equal(messages.length,0);

globalThis.fetch = async ()=>({ok:false,status:503,json:async()=>({error:'Service unavailable'})});
await panel.cancelJob('job');
assert.equal(panel.cancelling.has('job'),false);
assert.ok(panel.cancelErrors.has('job'));
assert.deepEqual(messages,['Service unavailable']);

let confirmed = false;
globalThis.confirm = () => confirmed;
requests = 0;
globalThis.fetch = (url, options) => {
  requests++;
  assert.ok(url.endsWith('/production/jobs'));
  assert.equal(options.method, 'DELETE');
  return new Promise(resolve => { finish = resolve; });
};
await panel.cancelAll();
assert.equal(requests, 0);
confirmed = true;
const cancelling = panel.cancelAll();
assert.ok(bulk.disabled && control.disabled);
await panel.cancelAll();
await panel.cancelJob('job');
assert.equal(requests, 1);
finish({ok:true, json:async()=>({cancelled: 27})});
await cancelling;
assert.equal(panel.cancellingAll, false);
assert.equal(bulk.disabled, false);
assert.match(status.textContent, /27/);
assert.equal(refreshes, 3);
console.log('Cancellation feedback, duplicate-click handling, and visible request errors passed');

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.disabled = this.checked = false;
  }
  setAttribute(key, value) { this[key] = value; }
  addEventListener(event, handler) { this.listeners[event] = handler; }
  append(...children) { this.children.push(...children); }
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.listeners.close();
  }
  remove() {}
}

const body = new Element('body');
globalThis.document = { body, createElement: tag => new Element(tag) };
globalThis.localStorage = { getItem: () => null, setItem() {} };
const profiles = [
  { id: 'voice-a', revision: 'revision-a', label: 'Voice A', available: true },
  { id: 'voice-b', revision: 'revision-b', label: 'Voice B', available: true },
];
const [a, b] = profiles;
// Catalog rows carry the server's published-audio projection.
const narration = profile => ({ complete: true, profile: profile.id, profile_revision: profile.revision });
const served = (...narrations) => ({ availability: 'complete', narrations });
const audioRows = [
  { id: 'sample:001000', audio_status: served(narration(a), narration(b)) },
  { id: 'sample:002000', audio_status: served(narration(a)) },
  { id: 'sample:003000', audio_status: served(narration(a)) },
].map(row => ({ ...row, kind: 'audio', spoken_sha256: row.id }));
const queued = [{
  id: 'already-queued',
  lecture_id: audioRows[2].id,
  spoken_sha256: audioRows[2].spoken_sha256,
  profile: b.id,
  profile_revision: b.revision,
  state: 'queued',
  requested_blocks: null,
}];
const submissions = [];
globalThis.fetch = async (url, options) => {
  let data;
  if (url.endsWith('?probe=0')) {
    data = { schema: 'voice-profiles-v1', profiles, default_profile: a.id, tools_available: true };
  } else if (url.endsWith('?active=1')) {
    data = { jobs: queued };
  } else {
    assert.ok(url.endsWith('/prepare'));
    submissions.push(JSON.parse(options.body));
    data = { jobs: [] };
  }
  return { ok: true, json: async () => data };
};
const descendants = node => node.children.filter(child => child instanceof Element)
  .flatMap(child => [child, ...descendants(child)]);

bulkAudioControl(audioRows, 'Test scope').listeners.click();
const dialog = body.children[0];
try {
  await new Promise(resolve => setImmediate(resolve));
  const select = descendants(dialog).find(node => node.tag === 'select');
  const submit = descendants(dialog).find(node => node.tag === 'button' && node.className === 'primary');
  const anyVoice = descendants(dialog).find(node => node.type === 'checkbox');
  assert.equal(select.value, a.id);
  assert.equal(submit.disabled, true);

  select.value = b.id;
  select.onchange();
  assert.equal(submit.disabled, false);
  anyVoice.checked = true;
  anyVoice.onchange();
  assert.equal(submit.disabled, true);
  anyVoice.checked = false;
  anyVoice.onchange();
  assert.equal(submit.disabled, false);
  await submit.onclick();
  assert.deepEqual(submissions, [{
    profile: b.id, profile_revision: b.revision, coverage: 'voice', lecture_ids: [audioRows[1].id],
  }]);
} finally {
  dialog.close();
}
