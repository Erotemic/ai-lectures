// The last successful navigation catalog of each workspace, kept on this
// device so the library can render before the server answers. It is always
// revalidated against the server, never trusted as current.
//
// IndexedDB (unlike the Cache API) also works for a library served over plain
// HTTP on a local network. Entries record the client asset version, so a
// catalog cached by an older client is ignored after an upgrade; one entry per
// workspace is kept and overwritten.
const DATABASE = "ai-lectures-catalog";
const STORE = "navigation";
const ASSET_VERSION = new URL(import.meta.url).pathname.split("/").slice(-2, -1)[0] || "";

function open(indexedDB = globalThis.indexedDB) {
  return new Promise((resolve) => {
    if (!indexedDB) return resolve(null);
    try {
      const request = indexedDB.open(DATABASE, 1);
      request.onupgradeneeded = () => request.result.createObjectStore(STORE);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => resolve(null);
      request.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

/** A cached entry is usable only if it came from this client version and looks like a catalog. */
export function usableEntry(entry, version = ASSET_VERSION) {
  const catalog = entry?.catalog;
  return Boolean(entry && entry.version === version && catalog && typeof catalog.generation === "string"
    && Array.isArray(catalog.lectures) && Array.isArray(catalog.courses));
}

export async function readCachedCatalog(workspace, { indexedDB } = {}) {
  const db = await open(indexedDB);
  if (!db) return null;
  try {
    const entry = await new Promise((resolve) => {
      const request = db.transaction(STORE, "readonly").objectStore(STORE).get(workspace || "/");
      request.onsuccess = () => resolve(request.result || null);
      request.onerror = () => resolve(null);
    });
    return usableEntry(entry) ? entry : null;
  } catch {
    return null;
  } finally {
    db.close();
  }
}

export async function saveCachedCatalog(workspace, catalog, { indexedDB } = {}) {
  const db = await open(indexedDB);
  if (!db) return false;
  try {
    return await new Promise((resolve) => {
      const transaction = db.transaction(STORE, "readwrite");
      transaction.objectStore(STORE).put({ version: ASSET_VERSION, saved_at: Date.now(), catalog }, workspace || "/");
      transaction.oncomplete = () => resolve(true);
      transaction.onerror = () => resolve(false);
      transaction.onabort = () => resolve(false);
    });
  } catch {
    return false;  // Quota or private browsing: the library still works, uncached.
  } finally {
    db.close();
  }
}
