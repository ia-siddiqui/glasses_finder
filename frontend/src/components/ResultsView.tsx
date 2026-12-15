"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import { groupOf, limitsOf, loadSearch } from "@/lib/catalogue";
import { SORTS, SORT_LABELS, findFrames, parseSort, type Sort } from "@/lib/filter";
import { GROUP_LABELS, formatSearch, formatSize, parseSearch, type Search } from "@/lib/query";
import { useLoad } from "@/lib/useLoad";

import { LoadError } from "./LoadError";
import { ResultsList } from "./ResultsList";

export function ResultsView() {
  const params = useSearchParams();
  // Only the search itself, so that changing the order does not download it again.
  const parsed = parseSearch(params);
  const canonical = parsed && formatSearch(parsed);
  const search = useMemo(
    () => (canonical ? parseSearch(new URLSearchParams(canonical)) : null),
    [canonical],
  );
  const sort = parseSort(params.get("sort"));
  if (!search) {
    return (
      <div className="notice">
        <p>This search link is incomplete or has a mistake in it.</p>
        <Link href="/" className="button">
          Start a search
        </Link>
      </div>
    );
  }
  // The key gives each search its own state, such as how many results are shown.
  return <SearchResults key={formatSearch(search)} search={search} sort={sort} />;
}

function SearchResults({ search, sort }: { search: Search; sort: Sort }) {
  const router = useRouter();
  const result = useLoad(useCallback(() => loadSearch(search), [search]));
  const frames = useMemo(
    () => (result.status === "ready" ? findFrames(result.data.frames, search, sort) : []),
    [result, search, sort],
  );
  // Kept in the address, so a shared link shows the same order.
  const changeSort = (next: Sort) => {
    const address = `/results?${formatSearch(search)}${next === "best" ? "" : `&sort=${next}`}`;
    router.replace(address, { scroll: false });
  };

  return (
    <>
      <div className="summary">
        <p>
          {GROUP_LABELS[search.group]}, lens {describe(search.lens)}, bridge{" "}
          {describe(search.bridge)}
        </p>
        <Link href={`/?${formatSearch(search)}`}>Change search</Link>
      </div>
      <div className="toolbar">
        <p role="status" className="count">
          {result.status === "loading" && "Finding glasses…"}
          {result.status === "ready" &&
            `${frames.length} ${frames.length === 1 ? "match" : "matches"}`}
        </p>
        {result.status === "ready" && frames.length > 1 && (
          <label className="sort">
            Sort by{" "}
            <select value={sort} onChange={(event) => changeSort(parseSort(event.target.value))}>
              {SORTS.map((option) => (
                <option key={option} value={option}>
                  {SORT_LABELS[option]}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {result.status === "failed" && <LoadError onRetry={result.retry} />}
      {result.status === "ready" &&
        (frames.length > 0 ? (
          <>
            <p className="hint">
              Prices and stock can change, so check them with the retailer before you buy.
            </p>
            {/* A new order starts again from the first page. */}
            <ResultsList key={sort} frames={frames} retailers={result.data.manifest.retailers} />
          </>
        ) : (
          <NoResults search={search} entry={groupOf(result.data.manifest, search.group)} />
        ))}
    </>
  );
}

const describe = (range: Search["lens"]) => (range ? `${formatSize(range)} mm` : "any size");

function NoResults({ search, entry }: { search: Search; entry: ReturnType<typeof groupOf> }) {
  const label = GROUP_LABELS[search.group].toLowerCase();
  const limits = entry && limitsOf(entry);
  return (
    <div className="notice">
      <p>No glasses match this search. Try a range that is 1 or 2 mm wider on each side.</p>
      {limits && (
        <p>
          Sizes for {label} go from {limits.lens.min} to {limits.lens.max} mm for lenses, and from{" "}
          {limits.bridge.min} to {limits.bridge.max} mm for bridges.
        </p>
      )}
    </div>
  );
}
