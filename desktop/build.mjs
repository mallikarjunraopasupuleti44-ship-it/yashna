import { build } from "esbuild";
import { mkdir, copyFile } from "node:fs/promises";
await mkdir("dist", { recursive: true });
for (const name of [
  "main",
  "preload",
  "library-preload",
  "downloads-preload",
]) {
  await build({
    entryPoints: [`src/${name}.ts`],
    outfile: `dist/${name}.cjs`,
    bundle: true,
    platform: "node",
    external: ["electron"],
  });
}
await build({
  entryPoints: ["src/ui.tsx", "src/library.tsx", "src/downloads.tsx"],
  outdir: "dist",
  bundle: true,
  platform: "browser",
  define: { "process.env.NODE_ENV": '"production"' },
});
for (const file of [
  "index.html",
  "private.html",
  "private-downloads.html",
  "library.html",
  "downloads.html",
  "style.css",
])
  await copyFile("src/" + file, "dist/" + file);
