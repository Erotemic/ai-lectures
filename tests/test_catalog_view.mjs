import assert from "node:assert/strict";
import { audioChanges, catalogView, fullView, mergeCatalog, navigationView, sameCatalog, sameContent } from "../ailectures/static/catalog-view.mjs";

assert.equal(catalogView("/", ""), navigationView);
assert.equal(catalogView("/lectures/music/001000", "?release=historical"), navigationView);
assert.equal(catalogView("/collections/music%3Amain", "?find=octave"), "?view=collection&id=music%3Amain");
assert.equal(catalogView("/", "?category=Music&q=octave"), "?view=category&id=Music");
assert.equal(catalogView("/", "?q=Overtone"), "?view=search&id=overtone");
assert.equal(catalogView("/", "?q=Overtone&view=all"), fullView);
assert.equal(catalogView("/stats", ""), fullView);

const navigation = {
  generation: "one", visual_generation: "art",
  lectures: [{ id: "music:001000" }, { id: "music:002000" }],
  courses: [{ id: "music:main", lectures: ["music:001000", "music:002000"] }],
};
const scoped = {
  generation: "one", visual_generation: "art",
  lectures: [{ id: "music:002000", description: "An overtone" }],
  courses: [], search_total: 1,
};
const merged = mergeCatalog(navigation, scoped);
assert.equal(merged.lectures[0].id, "music:001000");
assert.equal(merged.lectures[1].description, "An overtone");
assert.deepEqual(merged.courses, navigation.courses);
assert.deepEqual([...merged.search.matches], ["music:002000"]);
assert.equal(navigation.lectures[1].description, undefined);
assert.equal(sameCatalog(navigation, scoped), true);
assert.equal(sameCatalog(navigation, { ...scoped, visual_generation: "new art" }), false);

// Compact routes never wait for the full catalog.
for (const path of ["/production", "/settings", "/learning-map", "/learning-plan", "/metadata-audit"])
  assert.equal(catalogView(path, ""), navigationView);

// A publication changes audio facts but not content: details loaded earlier
// stay usable and take the current audio facts from the navigation rows.
const published = {
  ...navigation, generation: "two", content_generation: "content",
  lectures: [{ id: "music:001000" }, { id: "music:002000", audio_status: { availability: "complete" } }],
};
const before = { ...scoped, content_generation: "content", lectures: [{ ...scoped.lectures[0], audio_status: { availability: "missing" } }] };
assert.equal(sameCatalog(published, before), false);
assert.equal(sameContent(published, before), true);
assert.equal(sameContent(published, { ...before, content_generation: "edited" }), false);
const current = mergeCatalog(published, before);
assert.equal(current.lectures[1].description, "An overtone");
assert.deepEqual(current.lectures[1].audio_status, { availability: "complete" });
assert.deepEqual(audioChanges({ lectures: [{ id: "music:002000" }, { id: "music:001000" }] }, published), ["music:002000"]);

// The full view keeps its own top-level data and is patched the same way.
const full = { generation: "one", content_generation: "content", packs: [{ id: "music", title: "Music" }],
  lectures: [{ id: "music:001000", description: "First" }, { id: "music:002000", audio_status: { availability: "missing" } }], courses: [] };
const patched = mergeCatalog(published, full, fullView);
assert.deepEqual(patched.packs, full.packs);
assert.equal(patched.lectures[0].description, "First");
assert.deepEqual(patched.lectures[1].audio_status, { availability: "complete" });
assert.equal(full.lectures[1].audio_status.availability, "missing");  // Inputs are not modified.
// Lectures and collections the navigation view no longer lists were removed.
const withdrawn = mergeCatalog({ ...published, courses: [] },
  { ...full, lectures: [...full.lectures, { id: "stories:001000" }], courses: [{ id: "stories:main" }] }, fullView);
assert.deepEqual(withdrawn.lectures.map(row => row.id), ["music:001000", "music:002000"]);
assert.deepEqual(withdrawn.courses, []);
console.log("catalog view ok");
