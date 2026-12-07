import assert from 'node:assert/strict';

globalThis.location = new URL('http://reader.test/custom-reader/lectures/example/000000');
const data = new Map();
globalThis.localStorage = {getItem: key => data.get(key), setItem: (key, value) => data.set(key, value)};
let requested;
globalThis.fetch = async (url, options) => {
  requested = {url, options};
  return {ok: true, json: async () => ({readings: []})};
};
const { api, workspaceURL, pagePath, lectureURL, getStored, store } = await import('../ailectures/static/api.mjs');
assert.equal(pagePath(), '/lectures/example/000000');
assert.equal(lectureURL('example:000000'), '/custom-reader/lectures/example/000000');
assert.equal(workspaceURL(lectureURL('example:000000')), lectureURL('example:000000'));
await api('/api/library/catalog');
assert.equal(requested.url, '/custom-reader/api/library/catalog');
await api('/api/listeners');
assert.equal(requested.url, '/custom-reader/api/listeners');
store('progress:device', {example: 1});
assert.deepEqual(getStored('progress:device'), {example: 1});
assert.ok(!data.has('ailectures:progress:device'));
assert.ok(data.has('ailectures:custom-reader:progress:device'));
const { preferredNarrator } = await import('../ailectures/static/lecture-audio.mjs');
const choices = [{key: 'profile:voice-default', server_default: true}, {key: 'profile:voice-selected'}];
assert.equal(preferredNarrator(choices, {}, {targetVariant: 'profile:voice-selected'}), choices[1]);
console.log('Custom workspace API, routes, local state and selected narrator remain scoped');
