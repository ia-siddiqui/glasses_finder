// A small made-up catalogue shared by the unit, component and browser tests.
import type { CatalogueFile, CatalogueFrame, Manifest } from "@/lib/generated-types";

let count = 0;

export function frame(changes: Partial<CatalogueFrame> = {}): CatalogueFrame {
  const id = changes.id ?? `asda:${++count}:52-18`;
  return {
    id,
    retailer: "asda",
    name: "Acme A1",
    brand: "Acme",
    colours: ["Black"],
    gender: "women",
    lens_mm: 52,
    bridge_mm: 18,
    arm_mm: 140,
    price_pence: 5000,
    availability: "in_stock",
    url: `https://opticians.asda.com/glasses/details/${id}`,
    ...changes,
  };
}

const women: CatalogueFrame[] = [
  frame({ id: "1", name: "Acme Narrow", lens_mm: 48, bridge_mm: 16 }),
  frame({ id: "2", name: "Acme Middle", lens_mm: 52, bridge_mm: 18 }),
  frame({ id: "3", name: "Acme Near", lens_mm: 53, bridge_mm: 18, retailer: "scrivens" }),
];
const womenWide: CatalogueFrame[] = [
  frame({ id: "4", name: "Acme Wide", lens_mm: 58, bridge_mm: 20 }),
];
const men: CatalogueFrame[] = Array.from({ length: 60 }, (_, index) =>
  frame({ id: `m${index}`, name: `Acme Man ${index}`, gender: "men", lens_mm: 56, bridge_mm: 19 }),
);

const file = (group: CatalogueFile["group"], frames: CatalogueFrame[]): CatalogueFile => ({
  schema_version: 1,
  group,
  frames,
});

export const manifest: Manifest = {
  schema_version: 1,
  generated_at: "2026-12-13T09:00:00Z",
  retailers: [
    { id: "asda", name: "Asda Opticians", updated_at: "2026-12-13T09:00:00Z" },
    { id: "scrivens", name: "Scrivens", updated_at: "2026-12-13T09:00:00Z" },
  ],
  groups: {
    men: {
      lens: [56, 56],
      bridge: [19, 19],
      files: [{ path: "men.000000000000.json", lens: [56, 56], count: men.length }],
    },
    women: {
      lens: [48, 58],
      bridge: [16, 20],
      files: [
        { path: "women-1.111111111111.json", lens: [48, 53], count: women.length },
        { path: "women-2.222222222222.json", lens: [58, 58], count: womenWide.length },
      ],
    },
  },
};

export const files: Record<string, unknown> = {
  "manifest.json": manifest,
  "men.000000000000.json": file("men", men),
  "women-1.111111111111.json": file("women", women),
  "women-2.222222222222.json": file("women", womenWide),
};
