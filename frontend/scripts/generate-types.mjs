// Generates src/lib/generated-types.ts from the JSON schemas in ../contracts, which the
// backend writes. Pass --check to fail if the saved file is out of date.
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";

import { compile } from "json-schema-to-typescript";

const contracts = new URL("../../contracts/", import.meta.url);
const target = fileURLToPath(new URL("../src/lib/generated-types.ts", import.meta.url));

const readSchema = async (name) => JSON.parse(await readFile(new URL(name, contracts), "utf8"));
const catalogue = await readSchema("catalogue.schema.json");
const manifest = await readSchema("manifest.schema.json");

// Titles on individual fields would each become a separate, needless type.
function dropFieldTitles(value, isDefinition = false) {
  if (Array.isArray(value)) return value.map((item) => dropFieldTitles(item));
  if (value === null || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key, item]) => key !== "title" || typeof item !== "string" || isDefinition)
      .map(([key, item]) => [
        // The generator only understands fixed-length lists in the older "items" form.
        key === "prefixItems" ? "items" : key,
        key === "$defs"
          ? Object.fromEntries(Object.entries(item).map(([k, v]) => [k, dropFieldTitles(v, true)]))
          : dropFieldTitles(item),
      ]),
  );
}

const withoutDefinitions = (schema) =>
  Object.fromEntries(Object.entries(schema).filter(([key]) => !key.startsWith("$")));

// Compiled as one schema, so shared types such as Retailer are only written once.
const combined = dropFieldTitles({
  title: "Contracts",
  type: "object",
  additionalProperties: false,
  required: ["catalogue", "manifest"],
  properties: {
    catalogue: { $ref: "#/$defs/CatalogueFile" },
    manifest: { $ref: "#/$defs/Manifest" },
  },
  $defs: {
    ...catalogue.$defs,
    ...manifest.$defs,
    CatalogueFile: withoutDefinitions(catalogue),
    Manifest: withoutDefinitions(manifest),
  },
});

const contents = await compile(combined, "Contracts", {
  additionalProperties: false,
  bannerComment:
    "// Generated from ../contracts by `npm run types`. Do not edit by hand.",
  style: { printWidth: 100 },
});

if (process.argv.includes("--check")) {
  const saved = await readFile(target, "utf8").catch(() => "");
  // Git may save the file with Windows line endings.
  if (saved.replaceAll("\r\n", "\n") !== contents) {
    console.error("generated-types.ts is out of date. Run `npm run types`.");
    process.exit(1);
  }
} else {
  await writeFile(target, contents);
}
