import path from "node:path";
import {
  lstatSync,
  realpathSync,
  mkdtempSync,
  linkSync,
  unlinkSync,
  rmdirSync,
} from "node:fs";

export function filename(raw: string) {
  let name = path.win32
    .basename(raw.normalize("NFKC"))
    .replace(/[<>:"/\\|?*\p{Cc}\p{Cf}]/gu, "_")
    .trim()
    .replace(/^[. ]+|[. ]+$/g, "");
  if (!name) name = "download";
  if (
    /^(con|prn|aux|nul|clock\$|conin\$|conout\$|com[0-9]|lpt[0-9])(?:[. ]|$)/i.test(
      name,
    )
  )
    name = "_" + name;
  // Bound UTF-8 length while preserving the real extension, including on Windows.
  const ext = path.extname(name);
  if (Buffer.byteLength(ext) > 32) return "download.unknown";
  let stem = Array.from(name.slice(0, name.length - ext.length))
    .slice(0, 120)
    .join("");
  while (Buffer.byteLength(stem) > 160)
    stem = Array.from(stem).slice(0, -1).join("");
  return stem + ext;
}
export function caution(name: string, mime = "") {
  if (
    /executable|msdownload|javascript|shellscript|x-sh|x-msdos|x-ms-installer/i.test(
      mime,
    )
  )
    return true;
  return !/\.(txt|png|jpe?g|gif|webp|mp3|wav|mp4|webm|pdf)$/i.test(name);
}
function identity(file: string, dir: boolean) {
  const s = lstatSync(file, { bigint: true });
  if (realpathSync(file) !== file || !(dir ? s.isDirectory() : s.isFile()))
    throw Error("Destination changed");
  return { dev: s.dev, ino: s.ino, size: s.size, mtime: s.mtimeNs };
}
function sameNode(
  a: ReturnType<typeof identity>,
  b: ReturnType<typeof identity>,
) {
  return a.dev === b.dev && a.ino === b.ino;
}
export function stageDownload(folder: string, raw: string) {
  if (
    !path.isAbsolute(folder) ||
    folder.startsWith("\\\\") ||
    folder.startsWith("//")
  )
    throw Error("Select a local folder");
  const root = realpathSync(folder);
  if (root.startsWith("\\\\")) throw Error("Select a local folder");
  const directory = identity(root, true);
  const staging = mkdtempSync(path.join(root, ".yashna-download-"));
  const stageId = identity(staging, true);
  const name = filename(raw),
    file = path.join(staging, name);
  function check() {
    if (
      !sameNode(identity(root, true), directory) ||
      !sameNode(identity(staging, true), stageId)
    )
      throw Error("Destination changed");
  }
  function cleanup() {
    try {
      check();
    } catch {
      return;
    }
    // Only remove the native item and its Chromium partial, never recurse.
    for (const p of [file, file + ".crdownload"]) {
      try {
        unlinkSync(p);
      } catch {
        /* absent or busy */
      }
    }
    try {
      rmdirSync(staging);
    } catch {
      /* leave unknown files alone */
    }
  }
  function finish() {
    check();
    const source = identity(file, false);
    if (lstatSync(file).nlink !== 1) throw Error("Unexpected download file");
    const parsed = path.parse(name);
    for (let n = 0; n < 10000; n++) {
      const finalName = n ? `${parsed.name} (${n})${parsed.ext}` : name;
      const target = path.join(root, finalName);
      try {
        linkSync(file, target);
      } catch (e) {
        if ((e as NodeJS.ErrnoException).code === "EEXIST") continue;
        throw Error("Cannot publish download");
      }
      return {
        name: finalName,
        resolve() {
          const current = identity(target, false);
          if (
            !sameNode(directory, identity(root, true)) ||
            !sameNode(source, current) ||
            current.size !== source.size ||
            current.mtime !== source.mtime
          )
            throw Error("File changed");
          return target;
        },
      };
    }
    throw Error("Too many conflicting names");
  }
  return { file, finish, cleanup };
}
