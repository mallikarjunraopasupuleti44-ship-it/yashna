import type { Entry } from "./library-types";
export function findEntries(
  rows: Entry[],
  query: string,
  folder: string,
  days: number,
  sort: string,
) {
  const term = query.trim().toLowerCase(),
    cutoff = days > 0 ? Date.now() - days * 86400000 : 0;
  return rows
    .filter(
      (r) =>
        r.time >= cutoff &&
        (!folder || r.folder === folder) &&
        [r.url, r.title, r.folder].some((s) => s.toLowerCase().includes(term)),
    )
    .sort((a, b) => {
      if (sort === "title")
        return a.title.localeCompare(b.title) || a.id - b.id;
      if (sort === "count" && a.count !== b.count) return b.count - a.count;
      return b.time - a.time || b.id - a.id;
    });
}
