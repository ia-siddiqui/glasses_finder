// Finds and orders the frames that match a search.
import type { CatalogueFrame } from "./generated-types";
import type { Search, SizeRange } from "./query";

const contains = ({ min, max }: SizeRange, value: number) => value >= min && value <= max;

/** How far a size is from the exact value, or from the middle of the range. */
const distance = ({ min, max }: SizeRange, value: number) => Math.abs(value - (min + max) / 2);

/** Matching frames: closest in size first, then cheapest, then by retailer. */
export function findFrames(
  frames: readonly CatalogueFrame[],
  { lens, bridge }: Pick<Search, "lens" | "bridge">,
): CatalogueFrame[] {
  const closeness = (frame: CatalogueFrame) =>
    distance(lens, frame.lens_mm) + distance(bridge, frame.bridge_mm);
  return frames
    .filter((frame) => contains(lens, frame.lens_mm) && contains(bridge, frame.bridge_mm))
    .sort(
      (a, b) =>
        closeness(a) - closeness(b) ||
        a.price_pence - b.price_pence ||
        a.retailer.localeCompare(b.retailer) ||
        a.id.localeCompare(b.id),
    );
}
