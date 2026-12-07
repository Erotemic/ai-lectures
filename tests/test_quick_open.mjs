import assert from "node:assert/strict";
import { matchRank, quickOpenSections } from "../ailectures/static/quick-open.mjs";

const lectures = [
  { id: "music:001000", title: "Intervals and the Octave", kind: "audio" },
  { id: "music:002000", title: "The Overtone Series", kind: "audio" },
  { id: "history:001000", title: "Octavian and the Roman Principate", kind: "audio" },
  { id: "slides:001000", title: "Octave slides", kind: "presentation" },
];
const courses = [{ id: "music:main", title: "Music Theory", lectures: ["music:001000", "music:002000"] }];
const paths = { lecture: (id) => "/lectures/" + id.replace(":", "/"), collection: (id) => "/collections/" + id,
  search: (q) => "/?q=" + q };

// Every query word must match; title prefixes outrank later words and ids.
assert.equal(matchRank("oct", "Octave slides") < matchRank("oct", "Intervals and the Octave"), true);
assert.equal(matchRank("octave roman", "Intervals and the Octave"), null);
assert.notEqual(matchRank("002000", "The Overtone Series", "music:002000"), null);
assert.equal(matchRank("   ", "anything"), null);

// Without a query: unfinished listening first, then recent visits and favorites.
const progress = {
  "music:002000": { lecture_id: "music:002000", updated_at: "2026-12-07T10:00:00Z" },
  "music:001000": { lecture_id: "music:001000", updated_at: "2026-12-07T11:00:00Z", completed: true },
  "gone:001000": { lecture_id: "gone:001000", updated_at: "2026-12-07T12:00:00Z" },
};
const empty = quickOpenSections("", { lectures, courses, progress, paths,
  favorite: (id) => id === "history:001000", visits: [{ path: "/collections/music:main", title: "Music Theory", kind: "collection" }] });
assert.deepEqual(empty.map((section) => section.title), ["Continue listening", "Recently visited", "Favorites"]);
assert.deepEqual(empty[0].items.map((item) => item.id), ["music:002000"]);  // Completed and missing lectures omitted.
assert.equal(empty[2].items[0].path, "/lectures/history/001000");

// With a query: ranked lectures and collections, then the full-text search.
const found = quickOpenSections("octa", { lectures, courses, paths });
assert.deepEqual(found[0].items.map((item) => item.id), ["slides:001000", "history:001000", "music:001000"]);
assert.equal(found.at(-1).items[0].path, "/?q=octa");
const collection = quickOpenSections("theory", { lectures, courses, paths });
assert.equal(collection[0].items[0].kind, "collection");
assert.equal(quickOpenSections("", { paths }).length, 0);
console.log("quick open ok");
