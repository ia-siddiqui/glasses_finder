import { describe, expect, it } from "vitest";

import { findFrames, parseSort } from "@/lib/filter";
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

  it("ignores a size set to any", () => {
    const frames = [
      frame({ name: "a", lens_mm: 50, bridge_mm: 16 }),
      frame({ name: "b", lens_mm: 50, bridge_mm: 22 }),
      frame({ name: "c", lens_mm: 54, bridge_mm: 16 }),
    ];
    expect(names(findFrames(frames, { lens: only(50), bridge: null }))).toEqual(["a", "b"]);
    expect(names(findFrames(frames, { lens: null, bridge: only(16) }))).toEqual(["a", "c"]);
  });

  it("orders by the size that was given", () => {
    const frames = [
      frame({ name: "far", lens_mm: 50, bridge_mm: 18, price_pence: 1 }),
      frame({ name: "near", lens_mm: 52, bridge_mm: 30, price_pence: 2 }),
    ];
    const search = { lens: { min: 50, max: 54 }, bridge: null };
    expect(names(findFrames(frames, search))).toEqual(["near", "far"]);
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

  describe("sorting", () => {
    const frames = [
      frame({ name: "b frame", id: "1", lens_mm: 52, price_pence: 3000 }),
      frame({ name: "Frame 10", id: "2", lens_mm: 50, price_pence: 1000 }),
      frame({ name: "frame 9", id: "3", lens_mm: 51, price_pence: 2000 }),
      frame({ name: "A frame", id: "4", lens_mm: 50, price_pence: 2000 }),
    ];
    const search = { lens: only(52), bridge: null };
    const sorted = (sort: Parameters<typeof findFrames>[2]) =>
      names(findFrames(frames, { lens: { min: 50, max: 52 }, bridge: null }, sort));

    it("puts the best size first by default", () => {
      expect(names(findFrames(frames, search))).toEqual(["b frame"]);
      expect(sorted("best")).toEqual(["frame 9", "Frame 10", "A frame", "b frame"]);
    });

    it("sorts by price, breaking ties by size", () => {
      expect(sorted("price-low")).toEqual(["Frame 10", "frame 9", "A frame", "b frame"]);
      expect(sorted("price-high")).toEqual(["b frame", "frame 9", "A frame", "Frame 10"]);
    });

    it("sorts names the way people read them", () => {
      expect(sorted("name")).toEqual(["A frame", "b frame", "frame 9", "Frame 10"]);
    });

    it.each([
      ["price-low", "price-low"],
      ["name", "name"],
      [null, "best"],
      ["cheapest", "best"],
      ["toString", "best"],
    ])("reads %j from the address as %j", (value, expected) => {
      expect(parseSort(value)).toBe(expected);
    });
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
