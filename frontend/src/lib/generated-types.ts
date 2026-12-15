// Generated from ../contracts by `npm run types`. Do not edit by hand.

/**
 * The choices on the search page, each backed by its own catalogue files.
 */
export type CatalogueGroup = "men" | "women" | "kids";
export type Retailer =
  | "asda"
  | "selectspecs"
  | "vision_express"
  | "scrivens"
  | "direct_sight"
  | "glasses2you"
  | "perfect_glasses"
  | "feel_good_contacts";
export type Gender = "men" | "women" | "unisex" | "unknown";

export interface Contracts {
  catalogue: CatalogueFile;
  manifest: Manifest;
}
/**
 * One downloadable file of frames for a search group.
 */
export interface CatalogueFile {
  schema_version: 1;
  group: CatalogueGroup;
  frames: CatalogueFrame[];
}
/**
 * The public facts shown on a search result card.
 */
export interface CatalogueFrame {
  id: string;
  retailer: Retailer;
  name: string;
  brand: string | null;
  colours: string[];
  gender: Gender;
  lens_mm: number;
  bridge_mm: number;
  arm_mm: number | null;
  price_pence: number;
  availability: "in_stock" | "limited" | "in_store_only" | "unknown";
  url: string;
  image_url?: string | null;
}
/**
 * The small file the website reads first. Groups without frames are left out.
 */
export interface Manifest {
  schema_version: 1;
  generated_at: string;
  retailers: ManifestRetailer[];
  groups: {
    [k: string]: ManifestGroup;
  };
}
export interface ManifestRetailer {
  id: Retailer;
  name: string;
  updated_at: string;
}
/**
 * Size limits for a search group and the files that hold its frames.
 */
export interface ManifestGroup {
  /**
   * @minItems 2
   * @maxItems 2
   */
  lens: [number, number];
  /**
   * @minItems 2
   * @maxItems 2
   */
  bridge: [number, number];
  /**
   * @minItems 1
   */
  files: [ManifestFile, ...ManifestFile[]];
}
/**
 * A catalogue file and the lens widths it covers.
 */
export interface ManifestFile {
  path: string;
  /**
   * @minItems 2
   * @maxItems 2
   */
  lens: [number, number];
  count: number;
}
