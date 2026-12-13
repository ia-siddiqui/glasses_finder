import { describe, expect, it } from "vitest";

import {
  EMPTY_SIZE,
  checkSize,
  fitToLimits,
  formatSearch,
  parseSearch,
  toSizeInput,
  type SizeInput,
} from "@/lib/query";

const parse = (query: string) => parseSearch(new URLSearchParams(query));
const limits = { min: 44, max: 60 };
const exact = (value: string): SizeInput => ({ ...EMPTY_SIZE, exact: value });
const range = (min: string, max: string): SizeInput => ({ ...EMPTY_SIZE, mode: "range", min, max });

describe("parseSearch", () => {
  it("reads exact values and ranges", () => {
    expect(parse("gender=women&lens=50-54&bridge=18")).toEqual({
      group: "women",
      lens: { min: 50, max: 54 },
      bridge: { min: 18, max: 18 },
    });
  });

  it.each([
    "",
    "gender=women",
    "gender=women&lens=52",
    "gender=unisex&lens=52&bridge=18",
    "gender=toString&lens=52&bridge=18",
    "gender=women&lens=54-50&bridge=18",
    "gender=women&lens=52.5&bridge=18",
    "gender=women&lens=-52&bridge=18",
    "gender=women&lens=50-&bridge=18",
    "gender=women&lens=52&bridge=abc",
    "gender=women&lens=52222&bridge=18",
  ])("rejects %j", (query) => {
    expect(parse(query)).toBeNull();
  });

  it.each(["gender=men&lens=50-54&bridge=18", "gender=kids&lens=44&bridge=14-16"])(
    "gives back the same address for %j",
    (query) => {
      expect(formatSearch(parse(query)!)).toBe(query);
    },
  );
});

describe("checkSize", () => {
  it.each(["44", "52", "60", " 52 "])("accepts %j", (value) => {
    const size = Number(value);
    expect(checkSize(exact(value), limits)).toEqual({ ok: true, range: { min: size, max: size } });
  });

  it.each(["", " ", "43", "61", "52.5", "abc", "-52", "5e1"])("rejects %j", (value) => {
    expect(checkSize(exact(value), limits)).toMatchObject({
      ok: false,
      field: "exact",
      message: "Enter a whole number from 44 to 60.",
    });
  });

  it("accepts ranges, including one size wide", () => {
    expect(checkSize(range("44", "60"), limits)).toEqual({ ok: true, range: limits });
    expect(checkSize(range("50", "50"), limits)).toMatchObject({ ok: true });
  });

  it("names the field that is wrong", () => {
    expect(checkSize(range("", "50"), limits)).toMatchObject({ ok: false, field: "min" });
    expect(checkSize(range("50", "70"), limits)).toMatchObject({ ok: false, field: "max" });
    expect(checkSize(range("55", "50"), limits)).toMatchObject({
      ok: false,
      field: "max",
      message: "The maximum must not be below the minimum.",
    });
  });

  it("ignores values left behind in the other mode", () => {
    expect(checkSize({ mode: "exact", exact: "50", min: "x", max: "y" }, limits).ok).toBe(true);
  });
});

describe("fitToLimits", () => {
  it("keeps valid sizes and moves the others inside", () => {
    expect(fitToLimits(exact("50"), limits).exact).toBe("50");
    expect(fitToLimits(range("30", "70"), limits)).toMatchObject({ min: "44", max: "60" });
  });

  it("leaves empty and unreadable text alone", () => {
    expect(fitToLimits(range("", "abc"), limits)).toMatchObject({ min: "", max: "abc" });
  });
});

describe("toSizeInput", () => {
  it("fills in the matching mode", () => {
    expect(toSizeInput({ min: 52, max: 52 })).toMatchObject({ mode: "exact", exact: "52" });
    expect(toSizeInput({ min: 50, max: 54 })).toMatchObject({ mode: "range", min: "50", max: "54" });
    expect(toSizeInput(null)).toEqual(EMPTY_SIZE);
  });
});
