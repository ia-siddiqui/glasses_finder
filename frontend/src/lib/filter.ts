// Finds and orders the frames that match a search.
import type { CatalogueFrame } from "./generated-types";
import type { Search, SizeRange } from "./query";

export const SORTS = ["best", "price-low", "price-high", "name"] as const;
export type Sort = (typeof SORTS)[number];

export const SORT_LABELS: Record<Sort, string> = {
  best: "Best match",
  "price-low": "Price: low to high",
  "price-high": "Price: high to low",
  name: "Name: A to Z",
};

/** Reads the sort from a results URL. Anything unknown falls back to the best match. */
export function parseSort(value: string | null): Sort {
  return SORTS.find((sort) => sort === value) ?? "best";
}

// A missing size is "any size": everything matches, and nothing is closer than anything else.
const contains = (range: SizeRange | null, value: number) =>
  !range || (value >= range.min && value <= range.max);

/** How far a size is from the exact value, or from the middle of the range. */
const distance = (range: SizeRange | null, value: number) =>
  range ? Math.abs(value - (range.min + range.max) / 2) : 0;

const names = new Intl.Collator("en-GB", { sensitivity: "base", numeric: true });

/**
 * Matching frames in the chosen order. Ties are broken by closeness in size, then price,
 * then retailer, so the order never changes between visits.
 */
export function findFrames(
  frames: readonly CatalogueFrame[],
  { lens, bridge }: Pick<Search, "lens" | "bridge">,
  sort: Sort = "best",
): CatalogueFrame[] {
  const closeness = (frame: CatalogueFrame) =>
    distance(lens, frame.lens_mm) + distance(bridge, frame.bridge_mm);
  const first: Record<Sort, (a: CatalogueFrame, b: CatalogueFrame) => number> = {
    best: () => 0,
    "price-low": (a, b) => a.price_pence - b.price_pence,
    "price-high": (a, b) => b.price_pence - a.price_pence,
    name: (a, b) => names.compare(a.name, b.name),
  };
  return frames
    .filter((frame) => contains(lens, frame.lens_mm) && contains(bridge, frame.bridge_mm))
    .sort(
      (a, b) =>
        first[sort](a, b) ||
        closeness(a) - closeness(b) ||
        a.price_pence - b.price_pence ||
        a.retailer.localeCompare(b.retailer) ||
        a.id.localeCompare(b.id),
    );
}
