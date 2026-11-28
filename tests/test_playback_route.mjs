import assert from "node:assert/strict";
import { followingLecture, precedingLecture } from "../ailectures/static/playback-route.mjs";

const a = "literature:001000", b = "literature:002000", c = "literature:003000";
const other = "history:001000";
const collection = { id: "literature:main", lectures: [a, b, c] };
const courses = [collection, { id: "history:main", lectures: [other] }];

assert.deepEqual(followingLecture(courses, collection.id, a), { course: collection, index: 0, next: b });
assert.deepEqual(followingLecture(courses, collection.id, b), { course: collection, index: 1, next: c });
assert.equal(followingLecture(courses, collection.id, c).next, null);
assert.deepEqual(followingLecture(courses, collection.id, other), { course: null, index: -1, next: null });
assert.deepEqual(followingLecture(courses, "removed", a), { course: null, index: -1, next: null });
assert.equal(precedingLecture(courses, collection.id, c).previous, b);
assert.equal(precedingLecture(courses, collection.id, b).previous, a);
assert.equal(precedingLecture(courses, collection.id, a).previous, null);
assert.equal(precedingLecture(courses, "removed", c).previous, null);
