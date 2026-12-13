"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";

import { groupOf, limitsOf, loadSearch } from "@/lib/catalogue";
import { findFrames } from "@/lib/filter";
import { GROUP_LABELS, formatSearch, formatSize, parseSearch, type Search } from "@/lib/query";
import { useLoad } from "@/lib/useLoad";

import { LoadError } from "./LoadError";
import { ResultsList } from "./ResultsList";

export function ResultsView() {
  const query = useSearchParams().toString();
  const search = useMemo(() => parseSearch(new URLSearchParams(query)), [query]);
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
  return <SearchResults key={formatSearch(search)} search={search} />;
}

function SearchResults({ search }: { search: Search }) {
  const result = useLoad(useCallback(() => loadSearch(search), [search]));
  const frames = useMemo(
    () => (result.status === "ready" ? findFrames(result.data.frames, search) : []),
    [result, search],
  );

  return (
    <>
      <div className="summary">
        <p>
          {GROUP_LABELS[search.group]}, lens {formatSize(search.lens)} mm, bridge{" "}
          {formatSize(search.bridge)} mm
        </p>
        <Link href={`/?${formatSearch(search)}`}>Change search</Link>
      </div>
      <p role="status" className="count">
        {result.status === "loading" && "Finding glasses…"}
        {result.status === "ready" &&
          `${frames.length} ${frames.length === 1 ? "match" : "matches"}`}
      </p>
      {result.status === "failed" && <LoadError onRetry={result.retry} />}
      {result.status === "ready" &&
        (frames.length > 0 ? (
          <>
            <p className="hint">
              Prices and stock can change, so check them with the retailer before you buy.
            </p>
            <ResultsList frames={frames} retailers={result.data.manifest.retailers} />
          </>
        ) : (
          <NoResults search={search} entry={groupOf(result.data.manifest, search.group)} />
        ))}
    </>
  );
}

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
