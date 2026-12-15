// Turns a search into a shareable URL and back, and checks what the user typed.
import type { CatalogueGroup } from "./generated-types";

export const GROUPS: readonly CatalogueGroup[] = ["men", "women", "kids"];
export const GROUP_LABELS: Record<CatalogueGroup, string> = {
  men: "Men",
  women: "Women",
  kids: "Kids",
};

/** Whole millimetres, including both ends. An exact size has equal ends. */
export interface SizeRange {
  min: number;
  max: number;
}

/** null means any size. A search always has at least one size. */
export interface Search {
  group: CatalogueGroup;
  lens: SizeRange | null;
  bridge: SizeRange | null;
}

export interface SizeLimits {
  lens: SizeRange;
  bridge: SizeRange;
}

/** One size control, exactly as typed. Hidden values are kept when the mode changes. */
export interface SizeInput {
  mode: "exact" | "range" | "any";
  exact: string;
  min: string;
  max: string;
}

export const EMPTY_SIZE: SizeInput = { mode: "exact", exact: "", min: "", max: "" };

const SIZE = /^(\d{1,3})(?:-(\d{1,3}))?$/;

function parseSize(value: string | null): SizeRange | null {
  const match = SIZE.exec(value ?? "");
  if (!match) return null;
  const min = Number(match[1]);
  const max = Number(match[2] ?? match[1]);
  return min <= max ? { min, max } : null;
}

export function formatSize({ min, max }: SizeRange): string {
  return min === max ? `${min}` : `${min}-${max}`;
}

export function isGroup(value: string | null): value is CatalogueGroup {
  return GROUPS.some((group) => group === value);
}

/** A size left out of the address means any size. Undefined means it is malformed. */
function readSize(value: string | null): SizeRange | null | undefined {
  return value === null ? null : (parseSize(value) ?? undefined);
}

/** Reads a results URL. Returns null if it is malformed or has no size at all. */
export function parseSearch(params: Pick<URLSearchParams, "get">): Search | null {
  const group = params.get("gender");
  const lens = readSize(params.get("lens"));
  const bridge = readSize(params.get("bridge"));
  if (!isGroup(group) || lens === undefined || bridge === undefined) return null;
  return lens || bridge ? { group, lens, bridge } : null;
}

export function formatSearch({ group, lens, bridge }: Search): string {
  const parts = [`gender=${group}`];
  if (lens) parts.push(`lens=${formatSize(lens)}`);
  if (bridge) parts.push(`bridge=${formatSize(bridge)}`);
  return parts.join("&");
}

/** A size from an earlier search. null was "any size". */
export function toSizeInput(range: SizeRange | null): SizeInput {
  if (!range) return { ...EMPTY_SIZE, mode: "any" };
  const [min, max] = [`${range.min}`, `${range.max}`];
  return range.min === range.max
    ? { ...EMPTY_SIZE, exact: min }
    : { mode: "range", exact: "", min, max };
}

export type SizeCheck =
  | { ok: true; range: SizeRange | null }
  | { ok: false; field: "exact" | "min" | "max"; message: string };

/** Checks a size control against what the chosen group really has. */
export function checkSize(input: SizeInput, limits: SizeRange): SizeCheck {
  if (input.mode === "any") return { ok: true, range: null };
  const fields = input.mode === "exact" ? (["exact"] as const) : (["min", "max"] as const);
  for (const field of fields) {
    const text = input[field].trim();
    const value = Number(text);
    if (!/^\d{1,3}$/.test(text) || value < limits.min || value > limits.max) {
      const message = `Enter a whole number from ${limits.min} to ${limits.max}.`;
      return { ok: false, field, message };
    }
  }
  if (input.mode === "exact") {
    const value = Number(input.exact);
    return { ok: true, range: { min: value, max: value } };
  }
  const range = { min: Number(input.min), max: Number(input.max) };
  if (range.min > range.max) {
    return { ok: false, field: "max", message: "The maximum must not be below the minimum." };
  }
  return { ok: true, range };
}

/** Moves typed sizes inside new limits after the group changes. Other text is left alone. */
export function fitToLimits(input: SizeInput, limits: SizeRange): SizeInput {
  const fit = (text: string) =>
    /^\d{1,3}$/.test(text.trim())
      ? `${Math.min(Math.max(Number(text), limits.min), limits.max)}`
      : text;
  return { mode: input.mode, exact: fit(input.exact), min: fit(input.min), max: fit(input.max) };
}
