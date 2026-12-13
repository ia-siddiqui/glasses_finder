// Copies a catalogue built by `glasses-finder publish` into public/data, which Git ignores.
// Usage: npm run data [-- path/to/catalogue]. The default is the private catalogue.
import { cp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL("..", import.meta.url));
const source = path.resolve(
  process.argv[2] ?? path.join(frontend, "../backend/data/catalogue-private"),
);
const target = path.join(frontend, "public/data");

// Read first, so a wrong path never deletes the current copy.
const manifest = JSON.parse(await readFile(path.join(source, "manifest.json"), "utf8"));
const names = Object.values(manifest.groups).flatMap((group) => group.files.map((f) => f.path));

await rm(target, { recursive: true, force: true });
for (const name of [...names, "manifest.json"]) {
  await cp(path.join(source, name), path.join(target, name));
}
console.log(`Copied ${names.length} catalogue files from ${source}`);
