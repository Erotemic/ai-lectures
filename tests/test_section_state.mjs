import assert from "node:assert/strict";
import { expandedSections, restoreSections } from "../ailectures/static/section-state.mjs";

// A minimal stand-in for the few DOM queries the helpers make.
function section({ id = "", className = "", href = null, text = "", open = false }) {
  const link = href && { getAttribute: () => href };
  const summary = { textContent: text, querySelector: () => link };
  return { id, className, open, querySelector: () => summary };
}
const page = nodes => ({ querySelectorAll: () => nodes });

const before = [
  section({ className: "compact-lecture", href: "/lectures/music/001000", text: "Intervals Partial", open: true }),
  section({ className: "compact-lecture", href: "/lectures/music/001000", text: "Intervals Partial" }),
  section({ id: "stats-section-collections", text: "Collections", open: true }),
  section({ className: "library-terms", text: "What are collections?" }),
];
const state = expandedSections(page(before));

// After a publication the audio label differs; the same sections reopen,
// a repeated lecture keeps its own state, and new sections keep defaults.
const after = [
  section({ className: "compact-lecture", href: "/lectures/music/001000", text: "Intervals Ready" }),
  section({ className: "compact-lecture", href: "/lectures/music/001000", text: "Intervals Ready", open: true }),
  section({ id: "stats-section-collections", text: "Collections (2)" }),
  section({ className: "library-terms", text: "What are collections?", open: false }),
  section({ className: "new", text: "Added", open: true }),
];
assert.equal(restoreSections(page(after), state), true);
assert.deepEqual(after.map(node => node.open), [true, false, true, false, true]);
assert.equal(restoreSections(page(after), state), false);
console.log("section state ok");
