// Open/closed state of a page's expandable sections across a re-render.
// Sections are keyed by identity (id, or class plus the summary's link
// target), not by labels a publication can change, such as audio status.

function sectionKeys(root) {
  const seen = new Map();
  return [...root.querySelectorAll("details")].map(node => {
    const summary = node.querySelector(":scope > summary");
    const target = summary?.querySelector("a[href]")?.getAttribute("href");
    const base = node.id ? "#" + node.id
      : node.className + "|" + (target ?? summary?.textContent.trim() ?? "");
    const count = seen.get(base) || 0;
    seen.set(base, count + 1);
    return [base + "|" + count, node];
  });
}

export function expandedSections(root) {
  return new Map(sectionKeys(root).map(([key, node]) => [key, node.open]));
}

/** Reapply recorded states; true when a section changed. */
export function restoreSections(root, expanded) {
  let changed = false;
  for (const [key, node] of sectionKeys(root)) {
    if (expanded.has(key) && node.open !== expanded.get(key)) {
      node.open = expanded.get(key);
      changed = true;
    }
  }
  return changed;
}
