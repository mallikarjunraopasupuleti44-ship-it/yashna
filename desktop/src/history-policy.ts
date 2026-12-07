// Preserve precise public reference pages. Arbitrary paths and page titles can
// contain message text, account identifiers or reset tokens.
export function locationForStorage(value: unknown) {
  if (typeof value !== "string" || value.length > 8192)
    throw Error("Invalid URL");
  let u: URL;
  try {
    u = new URL(value);
  } catch {
    throw Error("Invalid URL");
  }
  if (!["http:", "https:"].includes(u.protocol) || u.username || u.password)
    throw Error("Invalid URL");
  u.search = "";
  u.hash = "";
  return u;
}
export function publicVisit(raw: string, title: string) {
  let u: URL;
  try {
    u = locationForStorage(raw);
  } catch {
    return null;
  }
  const reference =
    u.protocol === "https:" &&
    !u.port &&
    ((u.hostname === "developer.mozilla.org" &&
      /^\/[a-zA-Z-]+\/docs\/[\w/.-]+$/.test(u.pathname)) ||
      (u.hostname === "en.wikipedia.org" &&
        /^\/wiki\/[A-Za-z0-9_().-]+$/.test(u.pathname)));
  return reference
    ? {
        url: u.href,
        title:
          (!/[?#]/.test(raw) && title.slice(0, 256)) ||
          decodeURIComponent(
            u.pathname.split("/").pop() || u.hostname,
          ).replaceAll("_", " "),
      }
    : { url: u.origin + "/", title: u.hostname };
}

// Bookmarks are user-authored. Refuse common capability links even when pasted.
export function bookmarkURL(raw: string) {
  const u = locationForStorage(raw);
  if (
    /(?:^|\/)(?:reset(?:-password)?|verify|invite|token|oauth|magic-link|callback|session)(?:\/|$)/i.test(
      decodeURIComponent(u.pathname),
    ) ||
    /[A-Za-z0-9_-]{48,}/.test(u.pathname)
  )
    throw Error("Sensitive bookmark URL");
  return u.href;
}
