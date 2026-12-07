export const navigationView = "?view=navigation";
export const fullView = "";

// Routes that need only compact navigation rows (ids, titles, kinds,
// collections and audio status), or no catalog at all.
const navigationRoutes = new Set(["/listening", "/production", "/settings", "/learning-map", "/learning-plan", "/metadata-audit"]);

export function catalogView(path, query) {
  const collection = /^\/(?:collections|courses)\/(.+)$/.exec(path);
  if (collection) return "?" + new URLSearchParams({ view: "collection", id: decodeURIComponent(collection[1]) });
  if (path.startsWith("/lectures/") || navigationRoutes.has(path)) return navigationView;
  if (path !== "/" && path !== "/collections" && path !== "/courses") return fullView;
  const params = new URLSearchParams(query);
  if (params.get("category")) return "?" + new URLSearchParams({ view: "category", id: params.get("category") });
  if ([...params.keys()].every(key => key === "q") && params.get("q")?.trim()) {
    const term = params.get("q").trim().toLocaleLowerCase();
    if (term.length <= 200) return "?" + new URLSearchParams({ view: "search", id: term });
  }
  return ["q", "tag", "audience", "audio", "sort", "view"].some(key => params.get(key)) ? fullView : navigationView;
}

/** Exactly the same library state, including published audio. */
export function sameCatalog(a, b) {
  return a && b && a.generation === b.generation && a.visual_generation === b.visual_generation;
}

/** The same authored content; published audio may differ (see audioFields). */
export function sameContent(a, b) {
  return a && b && (a.content_generation ?? a.generation) === (b.content_generation ?? b.generation)
    && a.visual_generation === b.visual_generation;
}

// The per-lecture facts a publication can change in a catalog row. The
// navigation view carries them for every lecture, so richer rows loaded
// earlier stay valid when only audio changed.
export const audioFields = ["audio_status", "earlier_audio_release"];

export function withCurrentAudio(row, current) {
  if (!current || current === row) return row;
  const next = { ...row };
  for (const field of audioFields) {
    if (field in current) next[field] = current[field];
    else delete next[field];
  }
  return next;
}

/** Lecture ids whose published audio facts differ between two catalogs. */
export function audioChanges(previous, next) {
  const before = new Map((previous?.lectures || []).map(row => [row.id, row]));
  return (next?.lectures || []).filter(row => {
    const old = before.get(row.id);
    return !old || audioFields.some(field => JSON.stringify(old[field]) !== JSON.stringify(row[field]));
  }).map(row => row.id);
}

export function mergeCatalog(navigation, details, view = null) {
  const current = new Map(navigation.lectures.map(row => [row.id, row]));
  if (view === fullView) {
    // The full view: its own top-level data, with current audio facts. The
    // navigation view lists every lecture and collection, so rows it no
    // longer has were removed and are not kept.
    const collections = new Set(navigation.courses.map(row => row.id));
    return {
      ...details,
      lectures: details.lectures.filter(row => current.has(row.id)).map(row => withCurrentAudio(row, current.get(row.id))),
      courses: details.courses.filter(row => collections.has(row.id)),
    };
  }
  function merge(base, selected, patch) {
    const richer = new Map(selected.map(row => [row.id, row]));
    return base.map(row => richer.has(row.id) ? patch(richer.get(row.id), row) : row);
  }
  return {
    ...navigation,
    lectures: merge(navigation.lectures, details.lectures, withCurrentAudio),
    courses: merge(navigation.courses, details.courses, row => row),
    ...(details.search_total === undefined ? {} : {
      search: { total: details.search_total, matches: new Set(details.lectures.map(row => row.id)) },
    }),
  };
}
