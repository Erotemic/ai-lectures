export const navigationView = "?view=navigation";
export const fullView = "";

export function catalogView(path, query) {
  const collection = /^\/(?:collections|courses)\/(.+)$/.exec(path);
  if (collection) return "?" + new URLSearchParams({ view: "collection", id: decodeURIComponent(collection[1]) });
  if (path.startsWith("/lectures/") || path === "/listening") return navigationView;
  if (path !== "/" && path !== "/collections" && path !== "/courses") return fullView;
  const params = new URLSearchParams(query);
  if (params.get("category")) return "?" + new URLSearchParams({ view: "category", id: params.get("category") });
  if ([...params.keys()].every(key => key === "q") && params.get("q")?.trim()) {
    const term = params.get("q").trim().toLocaleLowerCase();
    if (term.length <= 200) return "?" + new URLSearchParams({ view: "search", id: term });
  }
  return ["q", "tag", "audience", "audio", "sort", "view"].some(key => params.get(key)) ? fullView : navigationView;
}

export function sameCatalog(a, b) {
  return a && b && a.generation === b.generation && a.visual_generation === b.visual_generation;
}

export function mergeCatalog(navigation, details) {
  function merge(base, selected) {
    const richer = new Map(selected.map(row => [row.id, row]));
    return base.map(row => richer.get(row.id) || row);
  }
  return {
    ...navigation,
    lectures: merge(navigation.lectures, details.lectures),
    courses: merge(navigation.courses, details.courses),
    ...(details.search_total === undefined ? {} : {
      search: { total: details.search_total, matches: new Set(details.lectures.map(row => row.id)) },
    }),
  };
}
