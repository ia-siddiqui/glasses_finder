import { describe, expect, it } from "vitest";

import { findFrames } from "@/lib/filter";
import type { CatalogueFrame } from "@/lib/generated-types";

import { frame } from "../sample";

const names = (frames: CatalogueFrame[]) => frames.map((item) => item.name);
const only = (value: number) => ({ min: value, max: value });
const anyBridge = { min: 10, max: 30 };

describe("findFrames", () => {
  const sizes = [48, 49, 50, 51, 52].map((lens_mm) => frame({ name: `${lens_mm}`, lens_mm }));

  it("matches an exact size", () => {
    expect(names(findFrames(sizes, { lens: only(50), bridge: only(18) }))).toEqual(["50"]);
  });

  it("includes both ends of a range", () => {
    const found = findFrames(sizes, { lens: { min: 49, max: 51 }, bridge: only(18) });
    expect(names(found).sort()).toEqual(["49", "50", "51"]);
  });

  it("needs both sizes to match", () => {
    expect(findFrames(sizes, { lens: only(50), bridge: only(17) })).toEqual([]);
    expect(findFrames([], { lens: only(50), bridge: only(18) })).toEqual([]);
  });

  it("puts the sizes nearest the middle of the range first", () => {
    const frames = [
      frame({ name: "far", lens_mm: 50, bridge_mm: 20, price_pence: 1 }),
      frame({ name: "near", lens_mm: 51, bridge_mm: 18, price_pence: 2 }),
      frame({ name: "centre", lens_mm: 52, bridge_mm: 18, price_pence: 3 }),
    ];
    const search = { lens: { min: 50, max: 54 }, bridge: { min: 16, max: 20 } };
    expect(names(findFrames(frames, search))).toEqual(["centre", "near", "far"]);
  });

  it("treats sizes either side of a half as equally close", () => {
    const frames = [
      frame({ name: "dear", lens_mm: 50, price_pence: 2 }),
      frame({ name: "cheap", lens_mm: 51, price_pence: 1 }),
    ];
    const search = { lens: { min: 50, max: 51 }, bridge: anyBridge };
    expect(names(findFrames(frames, search))).toEqual(["cheap", "dear"]);
  });

  it("orders equal sizes by price, then retailer, then ID", () => {
    const frames = [
      frame({ name: "4", id: "b", retailer: "scrivens", price_pence: 2 }),
      frame({ name: "3", id: "a", retailer: "scrivens", price_pence: 2 }),
      frame({ name: "2", id: "c", retailer: "asda", price_pence: 2 }),
      frame({ name: "1", id: "d", retailer: "scrivens", price_pence: 1 }),
    ];
    const search = { lens: only(52), bridge: only(18) };
    expect(names(findFrames(frames, search))).toEqual(["1", "2", "3", "4"]);
    expect(frames[0].name).toBe("4"); // the downloaded list is not reordered
  });
});
