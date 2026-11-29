import assert from "node:assert/strict";
import { catalogView, fullView, mergeCatalog, navigationView, sameCatalog } from "../ailectures/static/catalog-view.mjs";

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
