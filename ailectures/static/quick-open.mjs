// Global navigation (Ctrl/⌘ K): continue listening, recent visits, favorites
// and searchable lectures and collections, from the compact catalog already
// loaded. The full-text search page remains one action away.
import { el, getStored, store } from "./api.mjs";
import { recentListening } from "./listening-history.mjs";

const RECENT_LIMIT = 12;
// Stored per workspace and device (api.mjs prefixes keys by workspace).
export function recentVisits() {
  return getStored("recent-visits", []);
}

/** Remember a visited lecture or collection page (newest first, no duplicates). */
export function recordVisit(visit, now = Date.now()) {
  if (!visit?.path || !visit.title) return;
  const visits = [{ ...visit, at: now }, ...recentVisits().filter((item) => item.path !== visit.path)];
  store("recent-visits", visits.slice(0, RECENT_LIMIT));
}

const normalize = (text) => String(text || "").toLocaleLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "");

/** Lower is better; null when the item does not match every query word. */
export function matchRank(query, title, id = "") {
  const words = normalize(query).split(/\s+/).filter(Boolean);
  if (!words.length) return null;
  const text = normalize(title);
  const key = normalize(id);
  let rank = 0;
  for (const word of words) {
    if (text.startsWith(word)) rank += 0;
    else if (text.includes(" " + word)) rank += 1;
    else if (text.includes(word)) rank += 2;
    else if (key.includes(word)) rank += 3;
    else return null;
  }
  return rank + Math.min(text.length, 200) / 1000;  // Prefer shorter titles among equals.
}

/**
 * Sections of destinations. Each item: { kind, id, title, path, detail? }.
 * paths: { lecture(id), collection(id), search(query) } build workspace links.
 */
export function quickOpenSections(query, { lectures = [], courses = [], progress = {}, favorite = () => false,
  visits = [], paths, limit = 40 }) {
  const byId = new Map(lectures.map((row) => [row.id, row]));
  const lectureItem = (row, detail) => ({ kind: "lecture", id: row.id, title: row.title, path: paths.lecture(row.id), detail });
  const trimmed = String(query || "").trim();
  if (!trimmed) {
    const continuing = recentListening(progress)
      .filter((position) => !position.completed && byId.has(position.lecture_id))
      .slice(0, 5).map((position) => lectureItem(byId.get(position.lecture_id), "Continue listening"));
    const favorites = lectures.filter((row) => favorite(row.id)).slice(0, 8).map((row) => lectureItem(row, "Favorite"));
    return [
      { title: "Continue listening", items: continuing },
      { title: "Recently visited", items: visits.slice(0, 8).map((visit) => ({ kind: visit.kind || "page", id: visit.path, title: visit.title, path: visit.path })) },
      { title: "Favorites", items: favorites },
    ].filter((section) => section.items.length);
  }
  const ranked = [];
  for (const course of courses) {
    const rank = matchRank(trimmed, course.title, course.id);
    if (rank !== null) ranked.push([rank - 0.5, { kind: "collection", id: course.id, title: course.title, path: paths.collection(course.id), detail: "Collection" }]);
  }
  for (const row of lectures) {
    const rank = matchRank(trimmed, row.title, row.id);
    if (rank !== null) ranked.push([rank, lectureItem(row, favorite(row.id) ? "Favorite" : row.kind === "presentation" ? "Presentation" : "Lecture")]);
  }
  ranked.sort((a, b) => a[0] - b[0] || a[1].title.localeCompare(b[1].title));
  return [
    { title: "Matches", items: ranked.slice(0, limit).map(([, item]) => item) },
    { title: "Search", items: [{ kind: "search", id: "search", title: `Search the library for “${trimmed}”`, path: paths.search(trimmed) }] },
  ].filter((section) => section.items.length);
}

/** Open the dialog; navigate(path) is called with the chosen destination. */
export function openQuickOpen({ sections, navigate }) {
  document.querySelector("#quick-open")?.remove();
  const input = el("input", {
    type: "search", role: "combobox", "aria-expanded": "true", "aria-controls": "quick-open-results",
    "aria-autocomplete": "list", "aria-label": "Go to a lecture, collection or recent page", placeholder: "Go to…",
    autocomplete: "off",
  });
  const list = el("div", { id: "quick-open-results", role: "listbox", "aria-label": "Destinations" });
  const dialog = el("dialog", { id: "quick-open", class: "quick-open", "aria-label": "Go to" },
    el("form", { method: "dialog" }, input, list,
      el("p", { class: "muted quick-open-help", text: "↑ ↓ to choose · Enter to open · Esc to close" })));
  let options = [], active = 0;
  const choose = (option) => {
    if (!option) return;
    dialog.close();
    navigate(option.dataset.path);
  };
  const highlight = (index) => {
    active = Math.max(0, Math.min(options.length - 1, index));
    options.forEach((option, i) => option.setAttribute("aria-selected", String(i === active)));
    if (options[active]) {
      input.setAttribute("aria-activedescendant", options[active].id);
      options[active].scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  };
  const draw = () => {
    const groups = sections(input.value);
    options = [];
    list.replaceChildren(...groups.map((group, g) => el("div", { role: "group", "aria-labelledby": `quick-open-group-${g}` },
      el("p", { id: `quick-open-group-${g}`, class: "quick-open-group", text: group.title }),
      ...group.items.map((item) => {
        const option = el("div", {
          id: `quick-open-option-${options.length}`, role: "option", class: "quick-open-option",
          "data-path": item.path, onclick: () => choose(option),
        }, el("span", { text: item.title }), item.detail ? el("small", { class: "muted", text: item.detail }) : null);
        options.push(option);
        return option;
      }))));
    if (!options.length) list.append(el("p", { class: "muted", text: input.value.trim() ? "No matching titles." : "Type to find a lecture or collection." }));
    highlight(0);
  };
  input.addEventListener("input", draw);
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") { event.preventDefault(); highlight(active + 1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); highlight(active - 1); }
    else if (event.key === "Enter") { event.preventDefault(); choose(options[active]); }
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  draw();
  dialog.showModal();
  input.focus();
  return dialog;
}
