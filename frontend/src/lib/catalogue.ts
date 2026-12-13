// Downloads the catalogue, checks it is usable and remembers it while the page is open.
import type {
  CatalogueFile,
  CatalogueFrame,
  CatalogueGroup,
  Manifest,
  ManifestGroup,
} from "./generated-types";
import type { Search, SizeLimits, SizeRange } from "./query";

const SCHEMA_VERSION = 1;

export class CatalogueError extends Error {
  override name = "CatalogueError";
}

const cache = new Map<string, Promise<unknown>>();

/** Forgets everything downloaded, so the next request starts again. */
export function clearCatalogue(): void {
  cache.clear();
}

async function download(name: string): Promise<unknown> {
  // File names change with their contents, so only the manifest can be out of date.
  const options: RequestInit = name === "manifest.json" ? { cache: "no-cache" } : {};
  try {
    const response = await fetch(`/data/${name}`, options);
    if (!response.ok) throw new CatalogueError(`${name}: HTTP ${response.status}`);
    return await response.json();
  } catch (error) {
    if (error instanceof CatalogueError) throw error;
    throw new CatalogueError(`${name}: could not be read`, { cause: error });
  }
}

function load<T>(name: string, isValid: (data: unknown) => data is T): Promise<T> {
  let request = cache.get(name) as Promise<T> | undefined;
  if (!request) {
    request = download(name).then((data) => {
      if (!isValid(data)) throw new CatalogueError(`${name}: unexpected format`);
      return data;
    });
    cache.set(name, request);
    // A failed download must not be remembered, or trying again would do nothing.
    request.catch(() => {
      if (cache.get(name) === request) cache.delete(name);
    });
  }
  return request;
}

const isObject = (data: unknown): data is Record<string, unknown> =>
  typeof data === "object" && data !== null;

// The backend checks every field before publishing. These checks catch a catalogue that
// was made for a different version of the website.
const isManifest = (data: unknown): data is Manifest =>
  isObject(data) &&
  data.schema_version === SCHEMA_VERSION &&
  isObject(data.groups) &&
  Array.isArray(data.retailers);

const isCatalogueFile = (data: unknown): data is CatalogueFile =>
  isObject(data) && data.schema_version === SCHEMA_VERSION && Array.isArray(data.frames);

export function loadManifest(): Promise<Manifest> {
  return load("manifest.json", isManifest);
}

export function groupOf(manifest: Manifest, group: CatalogueGroup): ManifestGroup | undefined {
  return manifest.groups[group];
}

export function limitsOf(group: ManifestGroup): SizeLimits {
  const toRange = ([min, max]: [number, number]): SizeRange => ({ min, max });
  return { lens: toRange(group.lens), bridge: toRange(group.bridge) };
}

/** Downloads the files of a group that can contain the given lens widths. */
export async function loadFrames(
  manifest: Manifest,
  group: CatalogueGroup,
  lens: SizeRange,
): Promise<CatalogueFrame[]> {
  const files = groupOf(manifest, group)?.files ?? [];
  const needed = files.filter((file) => file.lens[0] <= lens.max && file.lens[1] >= lens.min);
  const loaded = await Promise.all(needed.map((file) => load(file.path, isCatalogueFile)));
  return loaded.flatMap((file) => file.frames);
}

/** Starts downloading a group early, so results are ready when the user searches. */
export function preloadGroup(manifest: Manifest, group: CatalogueGroup): void {
  const { lens } = groupOf(manifest, group) ?? {};
  if (!lens) return;
  loadFrames(manifest, group, { min: lens[0], max: lens[1] }).catch(() => {
    // The results page downloads it again and reports any problem.
  });
}

/** Loads everything a search needs. */
export async function loadSearch(
  search: Search,
): Promise<{ manifest: Manifest; frames: CatalogueFrame[] }> {
  const attempt = async () => {
    const manifest = await loadManifest();
    return { manifest, frames: await loadFrames(manifest, search.group, search.lens) };
  };
  try {
    return await attempt();
  } catch {
    // The site may have been updated while this page was open, which removes the files
    // that the old manifest lists. A fresh manifest lists the new ones.
    clearCatalogue();
    return attempt();
  }
}
