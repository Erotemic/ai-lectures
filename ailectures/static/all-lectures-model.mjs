import { audioAvailability } from "./audio-status.mjs";
import { reactionValue } from "./reactions.mjs";
/** A flat catalog view never rewrites collection membership or playback order. */
import { lecturePackId, matchesLecture, matchesTag } from "./browse-model.mjs";
import { dateOrder, sortChronologically, chronologyRecord } from "./chronology.mjs";

export function allLectureRows(lectures, filters = {}, reactions = {}) {
  const byId = new Map(lectures.map(row => [row.id, row]));
  const rows = [...byId.values()].filter(row => {
    const availability = audioAvailability(row);
    const rating = reactionValue(reactions, row.id, "rating");
    const personal = filters.personal || "";
    const axis = dateOrder(filters.sort)?.axis;
    if (axis && filters.date && Boolean(chronologyRecord(row, axis)) !== (filters.date === "dated")) return false;
    return (!personal || (personal === "favorites" ? reactionValue(reactions, row.id, "favorite")
      : personal === "rated" ? rating !== null : personal === "unrated" ? rating === null
      : rating >= Number(personal)))
      && (!filters.category || row.categories?.includes(filters.category))
      && (!filters.pack || lecturePackId(row) === filters.pack)
      && matchesTag(row, filters.tag)
      && matchesLecture(row.id, id => byId.get(id), filters.q)
      && (!filters.audio || (filters.audio === "ready" ? availability === "complete"
        : filters.audio === "partial" ? availability === "partial" : ["missing", "stale"].includes(availability)));
  });
  const sort = filters.sort || "title";
  if (dateOrder(sort)) return sortChronologically(rows, sort);
  const minutes = row => row.estimated_minutes ?? (row.words || 0) / 145;
  return rows.sort((a, b) => {
    const difference = sort === "rating" ? (reactionValue(reactions, b.id, "rating") || 0) - (reactionValue(reactions, a.id, "rating") || 0)
      : sort === "id" ? a.id.localeCompare(b.id)
      : sort === "short" || sort === "long" ? (minutes(a) - minutes(b)) * (sort === "long" ? -1 : 1)
      : a.title.localeCompare(b.title);
    return difference || a.id.localeCompare(b.id);
  });
}
