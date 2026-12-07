import type { LibraryCommand } from "./library-types";
import type { Repository } from "./repository";
import { publicVisit, bookmarkURL } from "./history-policy.ts";
export async function libraryCommand(
  repository: Repository,
  c: LibraryCommand,
  current: () => { url: string; title: string },
  open: (url: string) => Promise<void>,
) {
  switch (c?.op) {
    case "settings":
      return repository.settings();
    case "configure":
      return repository.configure(c.enabled, c.days);
    case "list":
      return repository.list(c.kind);
    case "clear":
      return repository.clear();
    case "remove":
      return repository.remove(c.kind, c.id);
    case "save":
      return repository.save(c.id, c.url, c.title, c.folder);
    case "current": {
      const t = current();
      const preview = publicVisit(t.url, t.title);
      if (!preview) return null;
      try {
        return { ...preview, url: bookmarkURL(t.url) };
      } catch {
        return preview;
      }
    }
    case "open": {
      const entry = repository.item(c.kind, c.id);
      await open(entry.url);
      return;
    }
    default:
      throw Error("Unknown library command");
  }
}
