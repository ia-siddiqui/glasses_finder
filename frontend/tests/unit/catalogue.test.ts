import { beforeEach, describe, expect, it } from "vitest";

import {
  CatalogueError,
  clearCatalogue,
  loadFrames,
  loadManifest,
  loadSearch,
  preloadGroup,
} from "@/lib/catalogue";
import type { Search } from "@/lib/query";

import { fakeCatalogue } from "../fakeFetch";
import { manifest } from "../sample";

let site: ReturnType<typeof fakeCatalogue>;

beforeEach(() => {
  clearCatalogue();
  site = fakeCatalogue();
});

describe("loadManifest", () => {
  it("downloads once, even when asked twice at the same time", async () => {
    const [first, second] = await Promise.all([loadManifest(), loadManifest()]);
    expect(first).toEqual(manifest);
    expect(second).toBe(first);
    expect(site.requests).toEqual(["manifest.json"]);
  });

  it.each([
    ["missing", undefined],
    ["not JSON", "<html>"],
    ["empty", "null"],
    ["a newer format", { ...manifest, schema_version: 2 }],
    ["without groups", { ...manifest, groups: null }],
    ["unreachable", new TypeError("offline")],
  ])("fails when the file is %s, then works when tried again", async (_, contents) => {
    if (contents === undefined) delete site.served["manifest.json"];
    else site.served["manifest.json"] = contents;
    await expect(loadManifest()).rejects.toBeInstanceOf(CatalogueError);

    site.served["manifest.json"] = manifest;
    await expect(loadManifest()).resolves.toEqual(manifest);
  });
});

describe("loadFrames", () => {
  it.each([
    [{ min: 50, max: 52 }, ["women-1.111111111111.json"]],
    [{ min: 53, max: 58 }, ["women-1.111111111111.json", "women-2.222222222222.json"]],
    [{ min: 54, max: 57 }, []],
  ])("downloads only the files needed for %j", async (lens, expected) => {
    await loadFrames(manifest, "women", lens);
    expect(site.requests).toEqual(expected);
  });

  it("downloads every file when any lens width will do", async () => {
    await loadFrames(manifest, "women", null);
    expect(site.requests).toEqual(["women-1.111111111111.json", "women-2.222222222222.json"]);
  });

  it("returns nothing for a group that has no frames", async () => {
    expect(await loadFrames(manifest, "kids", { min: 40, max: 50 })).toEqual([]);
  });

  it("rejects a file in the wrong format", async () => {
    site.served["men.000000000000.json"] = { schema_version: 1 };
    await expect(loadFrames(manifest, "men", { min: 56, max: 56 })).rejects.toThrow("format");
  });
});

describe("preloadGroup", () => {
  it("makes the search instant", async () => {
    preloadGroup(manifest, "women");
    await loadFrames(manifest, "women", { min: 48, max: 58 });
    expect(site.requests).toHaveLength(2);
  });

  it("stays quiet about problems", async () => {
    delete site.served["men.000000000000.json"];
    preloadGroup(manifest, "men");
    preloadGroup(manifest, "kids");
    await new Promise((resolve) => setTimeout(resolve));
    expect(site.requests).toEqual(["men.000000000000.json"]);
  });
});

describe("loadSearch", () => {
  const search: Search = {
    group: "men",
    lens: { min: 56, max: 56 },
    bridge: { min: 19, max: 19 },
  };

  it("recovers when the site was updated while the page was open", async () => {
    await loadManifest();
    const renamed = structuredClone(manifest);
    renamed.groups.men.files[0].path = "men.333333333333.json";
    site.served["manifest.json"] = renamed;
    site.served["men.333333333333.json"] = site.served["men.000000000000.json"];
    delete site.served["men.000000000000.json"];

    const result = await loadSearch(search);
    expect(result.manifest).toEqual(renamed);
    expect(result.frames).toHaveLength(60);
  });

  it("gives up after a second failure", async () => {
    delete site.served["men.000000000000.json"];
    await expect(loadSearch(search)).rejects.toBeInstanceOf(CatalogueError);
    expect(site.requests.filter((name) => name === "manifest.json")).toHaveLength(2);
  });
});
